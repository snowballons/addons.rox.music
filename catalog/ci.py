"""The steps the workflows split around their write access.

`get_rox` downloads the rox build catalog.json pins and checks its hash.
`adopt` takes what a job without write access published and lets only
additions through to the checkout the job with write access commits: a
file already published can't be changed or removed, the lock can only
gain versions, and each new version has to be the file its review pinned.
`export_entries` reads a pull request's entries out of git as data, for a
job that must not check the pull request out.
"""

import json
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

from . import rox
from .entries import Refused
from .fetch import download, forge_hosts
from .pins import key
from .store import Store, sha256_of

ROX_MAX = 512 << 20
ENTRY_NAME = re.compile(r"^entries/[a-z0-9][a-z0-9-]{0,63}\.json$")
ENTRY_MAX = 1 << 20


def get_rox(config, into):
    """The rox catalog.json pins, downloaded, held to its hash and probed
    with a .roxr. Without all three nothing is checked or published."""
    pin = config.rox
    missing = [name for name in ("version", "url", "sha256", "binary") if not pin.get(name)]
    if missing:
        raise Refused(
            f"catalog.json pins no rox release (rox.{', rox.'.join(missing)} empty). The build checks every package "
            "with the pinned rox, and that has to be a release that has --check and reads .roxr files; "
            "CONTRIBUTING.md says how to set the pin"
        )

    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)
    archive = into / "rox.tar.gz"
    download(pin["url"], forge_hosts(config.forges, pin["url"]), ROX_MAX, archive)

    digest = sha256_of(archive)
    if digest != pin["sha256"]:
        raise Refused(f"the rox download's sha256 is {digest}, and catalog.json pins {pin['sha256']}")

    with tarfile.open(archive) as tar:
        source = tar.extractfile(tar.getmember(pin["binary"]))
        if source is None:
            raise Refused(f"{pin['binary']} in the rox download isn't a file")
        out = into / "rox"
        with open(out, "wb") as sink:
            shutil.copyfileobj(source, sink)
    out.chmod(0o755)

    why = rox.predates_roxr(out, into / "probe")
    if why:
        raise Refused(rox.predates(f"the pinned rox ({pin['version']})", why))

    return out


def adopt(current, proposed, pins=None):
    """Copies `proposed`'s new files into `current` and takes its lock, once
    every published version in `current` is in it unchanged, every new file
    matches the lock, and, given `pins`, every new version is the file its
    review pinned. Only the files the new versions name are copied."""
    before, after = Store(current), Store(proposed)

    problems = after.verify()
    for package_id, package in before.packages.items():
        theirs = after.packages.get(package_id)
        if theirs is None:
            problems.append(f"{package_id}: the proposed lock drops a published package")
            continue
        if theirs["kind"] != package["kind"]:
            problems.append(f"{package_id}: the proposed lock changes its kind")
        if theirs["versions"][-len(package["versions"]):] != package["versions"]:
            problems.append(f"{package_id}: the proposed lock changes a published version")

    added = []
    for package_id, package in after.packages.items():
        known = {v["file"] for v in before.packages.get(package_id, {}).get("versions", [])}
        for version in package["versions"]:
            if version["file"] in known:
                continue
            added.append((package_id, package, version))

            if pins is not None:
                pin = pins.get(key({"id": package_id, "source": package["source"], **version}))
                if pin is None or pin["sha256"] != version["sha256"]:
                    problems.append(f"{package_id} {version['tag']}: no review pinned the file the proposal publishes")

    if problems:
        raise Refused("; ".join(problems))

    for package_id, _, version in added:
        paths = [Path("files") / version["file"], Path("reports") / f"{version['file']}.json"]
        pictures = Path(proposed) / "previews" / package_id / version["sha256"][:12]
        if pictures.is_dir():
            paths += [p.relative_to(proposed) for p in sorted(pictures.iterdir())]

        for rel in paths:
            take(Path(proposed) / rel, Path(current) / rel)

    before.lock = after.lock
    before.save()


def take(source, target):
    # An artifact is a zip and holds no links, but a folder handed in by
    # hand could, and a link would copy whatever it points at.
    if source.is_symlink() or not source.is_file():
        raise Refused(f"{source} isn't a plain file")

    if target.exists():
        if sha256_of(target) != sha256_of(source):
            raise Refused(f"{target} would change a published file")
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def export_entries(repo, rev, into):
    """Every entries/<id>.json at `rev`, as plain files in `into`. Only
    regular files with an entry's name and size are written; a link, a
    folder or a submodule under entries/ is skipped and named."""
    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)

    listing = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-z", "-l", rev, "entries/"],
        capture_output=True, check=True,
    ).stdout.decode("utf-8", "replace")

    skipped = []
    for line in filter(None, listing.split("\0")):
        meta, path = line.split("\t", 1)
        mode, kind, obj, size = meta.split()
        if mode != "100644" or kind != "blob" or not ENTRY_NAME.match(path) or int(size) > ENTRY_MAX:
            skipped.append(path)
            continue

        blob = subprocess.run(["git", "-C", str(repo), "cat-file", "blob", obj], capture_output=True, check=True)
        (into / path.removeprefix("entries/")).write_bytes(blob.stdout)

    return skipped


def read_merged(path):
    """The merged pull requests a publish may take pins from, as written
    by the workflow from GitHub's API: [{"number", "head"}]."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [{"number": int(pr["number"]), "head": str(pr["head"])} for pr in data]
