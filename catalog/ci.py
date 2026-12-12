import gzip
import json
import re
import shutil
import subprocess
import tarfile
import zlib
from pathlib import Path

from . import kinds, rox
from .entries import Refused
from .fetch import download, forge_hosts
from .pins import key
from .store import Store, sha256_of

ROX_MAX = 512 << 20
ENTRY_NAME = re.compile(rf"^entries/({'|'.join(kinds.KINDS)})/[a-z0-9][a-z0-9-]{{0,63}}\.json$")
ENTRY_MAX = 1 << 20


def get_rox(config, into):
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

    out = into / "rox"
    try:
        with tarfile.open(archive) as tar:
            source = tar.extractfile(pinned_member(tar, pin["binary"]))
            with open(out, "wb") as sink:
                shutil.copyfileobj(source, sink)
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, zlib.error) as e:
        raise Refused(f"the rox download isn't a tarball that reads: {e}") from None
    out.chmod(0o755)

    why = rox.predates_roxr(out, into / "probe")
    if why:
        raise Refused(rox.predates(f"the pinned rox ({pin['version']})", why))

    return out


def pinned_member(tar, name):
    try:
        member = tar.getmember(name)
    except KeyError:
        tops = sorted({m.name.removeprefix("./").split("/", 1)[0] for m in tar.getmembers()})
        raise Refused(
            f"the rox download has no {name} (rox.binary in catalog.json); its top level holds {', '.join(tops) or 'nothing'}"
        ) from None

    # extractfile follows a link to whatever member it names, so only a regular file is read.
    if not member.isfile():
        raise Refused(f"{name} in the rox download isn't a plain file")

    return member


def adopt(current, proposed, pins=None):
    # The job that can push runs this on what the rox job wrote: additions only, each the pinned file.
    before, after = Store(current), Store(proposed)

    problems = after.verify()
    for name, package in before.packages.items():
        theirs = after.packages.get(name)
        if theirs is None:
            problems.append(f"{name}: the proposed lock drops a published package")
            continue
        if theirs["kind"] != package["kind"]:
            problems.append(f"{name}: the proposed lock changes its kind")
        if theirs["versions"][-len(package["versions"]):] != package["versions"]:
            problems.append(f"{name}: the proposed lock changes a published version")

    added = []
    for name, package in after.packages.items():
        if kinds.split(name) is None:
            continue
        kind, package_id = kinds.split(name)

        known = {v["file"] for v in before.packages.get(name, {}).get("versions", [])}
        for version in package["versions"]:
            if version["file"] in known:
                continue
            added.append((kind, package_id, version))

            if pins is not None:
                pin = pins.get(key({"kind": kind, "id": package_id, "source": package["source"], **version}))
                if pin is None or pin["sha256"] != version["sha256"]:
                    problems.append(f"{name} {version['tag']}: no review pinned the file the proposal publishes")

    if problems:
        raise Refused("; ".join(problems))

    for kind, package_id, version in added:
        paths = [Path("files") / version["file"], Path("reports") / f"{version['file']}.json"]
        pictures = Path(proposed) / "previews" / kind / package_id / version["sha256"][:12]
        if pictures.is_dir():
            paths += [p.relative_to(proposed) for p in sorted(pictures.iterdir())]

        for rel in paths:
            take(Path(proposed) / rel, Path(current) / rel)

    before.lock = after.lock
    before.save()


def take(source, target):
    # A link would copy whatever it points at.
    if source.is_symlink() or not source.is_file():
        raise Refused(f"{source} isn't a plain file")

    if target.exists():
        if sha256_of(target) != sha256_of(source):
            raise Refused(f"{target} would change a published file")
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def export_entries(repo, rev, into):
    # Reads entries out of git as data, so the review job never checks out the pull request.
    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)

    listing = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-r", "-z", "-l", rev, "entries/"],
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
        out = into / path.removeprefix("entries/")
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(blob.stdout)

    return skipped


def read_merged(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [{"number": int(pr["number"]), "head": str(pr["head"])} for pr in data]
