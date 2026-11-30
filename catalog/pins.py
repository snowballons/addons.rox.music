"""What a review pins: the exact file each new version was reviewed as, so
a publish ships that file and no other.

A pull request's check runs the pull request's own code, a fork's
included, so nothing it writes can be trusted to say what it fetched. The
review workflow, which runs only the base repository's code, fetches every
new version again, holds the hashes against the ones the check reported,
and when they agree records them as `pins/<pr>.json` on the `reviews`
branch, which only that workflow writes:

    {"pr": 12, "head": "<the commit reviewed>",
     "versions": [{"id", "source", "tag", "asset", "bytes", "sha256"}]}

A new head on the pull request makes a new review and replaces the record.
A publish reads the records of the pull requests merged in the commit it
publishes, only those whose head is the one merged, and publishes a
version only when the file it fetches has the pinned hash.
"""

import json
import re
from pathlib import Path

from .entries import Refused
from .fetch import fetch
from .review import lit
from .store import sha256_of

HEX64 = re.compile(r"^[0-9a-f]{64}$")
FIELDS = ("id", "source", "tag", "asset")


def key_of(package_id, source, tag, asset):
    return (package_id, source, tag, asset)


def key(version):
    return tuple(version[name] for name in FIELDS)


def fetch_new(config, entries, removed, store, scratch, assets=None):
    """Every version not yet published, fetched and hashed, nothing run.
    Answers the versions and what couldn't be fetched."""
    found, problems = [], []
    for package_id, entry in sorted(entries.items()):
        if package_id in removed:
            continue

        locked = store.packages.get(package_id)
        published = {version["tag"] for version in locked["versions"]} if locked else set()
        for version in entry.versions:
            if version["tag"] in published:
                continue

            tag, asset = version["tag"], version["asset"]
            try:
                path = fetch(config.forges, entry.source, tag, asset, entry.kind,
                             config.policy["max_bytes"][entry.kind], Path(scratch) / package_id / tag, assets)
            except Refused as e:
                problems.append(f"{package_id} {tag}: {e}")
                continue

            found.append({
                "id": package_id, "source": entry.source, "tag": tag, "asset": asset,
                "bytes": path.stat().st_size, "sha256": sha256_of(path),
            })

    return found, problems


def read_claimed(path):
    """The check's list of what it fetched. It's the pull request's word,
    so anything that isn't exactly that shape counts as nothing."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []

    claimed = []
    for item in data:
        if not isinstance(item, dict) or not all(isinstance(item.get(name), str) for name in FIELDS):
            continue
        if not isinstance(item.get("sha256"), str) or not HEX64.match(item["sha256"]):
            continue
        claimed.append(item)
    return claimed


def compare(fetched, claimed):
    """What doesn't match between this fetch and the check's, as lines. A
    version the check reported that's published since is no concern."""
    theirs = {key(item): item["sha256"] for item in claimed}
    lines = []
    for item in fetched:
        seen = theirs.get(key(item))
        if seen is None:
            lines.append(f"{item['id']} {item['tag']}: the check didn't report fetching it")
        elif seen != item["sha256"]:
            lines.append(f"{item['id']} {item['tag']}: the check fetched sha256 {seen}, and this fetch got {item['sha256']}")
    return lines


def record(pins_dir, pr, head, fetched, mismatches):
    """Writes the pin for `pr`, replacing any earlier one, or removes it
    when there's nothing to pin or the fetches disagree. Answers the
    record written, or None."""
    path = Path(pins_dir) / f"{int(pr)}.json"

    if mismatches or not fetched:
        if path.exists():
            path.unlink()
        return None

    data = {"pr": int(pr), "head": head, "versions": sorted(fetched, key=key)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return data


def select(pins_dir, merged):
    """The pins a publish may use: those of the pull requests in `merged`,
    each a {"number", "head"}, whose recorded head is the one merged. Two
    pull requests pinning one version to different files pin neither."""
    pins, clashes = {}, set()

    for pr in merged:
        path = Path(pins_dir) / f"{int(pr['number'])}.json"
        if not path.is_file():
            continue

        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("head") != pr["head"]:
            continue

        for version in data["versions"]:
            pinned = {"sha256": version["sha256"], "bytes": version["bytes"], "pr": data["pr"]}
            seen = pins.get(key(version))
            if seen and seen["sha256"] != pinned["sha256"]:
                clashes.add(key(version))
            pins.setdefault(key(version), pinned)

    for clash in clashes:
        del pins[clash]
    return pins


def header(written, mismatches, problems, outside):
    """The words the review workflow puts above the check's review. Every
    value in them is a slug, a schema-checked tag or asset, or a hash."""
    blocks = []

    if written:
        blocks.append("**Pinned for publishing.** The base repository fetched these files itself, and they're the ones the check below reviewed. Publishing takes them byte for byte:")
        blocks.append("\n".join(
            f"- `{v['id']}` `{v['tag']}` `{v['asset']}`: sha256 `{v['sha256']}`, {v['bytes']:,} bytes"
            for v in written["versions"]
        ))
    elif mismatches:
        blocks.append("**Nothing is pinned.** What the base repository fetched for this comment isn't what the check reviewed:")
        blocks.append("\n".join(f"- {lit(line)}" for line in mismatches))
        blocks.append("Re-run the check or push a commit for a new review.")
    else:
        blocks.append("Nothing new to publish, so nothing is pinned.")

    if problems:
        blocks.append("These couldn't be fetched:")
        blocks.append("\n".join(f"- {lit(line)}" for line in problems))

    if outside:
        blocks.append(
            "This pull request changes files outside `entries/` and `removed.json`, so the review below was "
            "written by the pull request's own code. The pin above wasn't."
        )

    return "\n\n".join(blocks) + "\n"
