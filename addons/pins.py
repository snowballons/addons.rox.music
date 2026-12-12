import json
import re
from pathlib import Path

from .entries import Refused
from .fetch import fetch
from .review import lit
from .store import sha256_of

HEX64 = re.compile(r"^[0-9a-f]{64}$")
FIELDS = ("kind", "id", "source", "tag", "asset")


def key_of(kind, package_id, source, tag, asset):
    return (kind, package_id, source, tag, asset)


def key(version):
    return tuple(version[name] for name in FIELDS)


def fetch_new(config, entries, removed, store, scratch, assets=None):
    # The check ran the pull request's code, so what it says it fetched isn't trusted:
    # fetch again here, running nothing.
    found, problems = [], []
    for name, entry in sorted(entries.items()):
        if name in removed:
            continue

        locked = store.packages.get(name)
        published = {version["tag"] for version in locked["versions"]} if locked else set()
        for version in entry.versions:
            if version["tag"] in published:
                continue

            tag, asset = version["tag"], version["asset"]
            try:
                path = fetch(config.forges, entry.source, tag, asset, entry.kind,
                             config.policy["max_bytes"][entry.kind], Path(scratch) / entry.kind / entry.id / tag, assets)
            except Refused as e:
                problems.append(f"{name} {tag}: {e}")
                continue

            found.append({
                "kind": entry.kind, "id": entry.id, "source": entry.source, "tag": tag, "asset": asset,
                "bytes": path.stat().st_size, "sha256": sha256_of(path),
            })

    return found, problems


def read_claimed(path):
    # The pull request's word: anything that isn't exactly this shape counts as nothing.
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
    theirs = {key(item): item["sha256"] for item in claimed}
    lines = []
    for item in fetched:
        seen = theirs.get(key(item))
        if seen is None:
            lines.append(f"{item['kind']}/{item['id']} {item['tag']}: the check didn't report fetching it")
        elif seen != item["sha256"]:
            lines.append(f"{item['kind']}/{item['id']} {item['tag']}: the check fetched sha256 {seen}, and this fetch got {item['sha256']}")
    return lines


def record(pins_dir, pr, head, fetched, mismatches):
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
    # A pin counts only for the head that was merged. Two pins of one version to different files pin neither.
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
    # Raw values here are slugs, schema-checked tags and assets, or hashes. The rest goes through lit().
    blocks = []

    if written:
        blocks.append("**Pinned for publishing.** The base repository fetched these files itself, and they're the ones the check below reviewed. Publishing takes them byte for byte:")
        blocks.append("\n".join(
            f"- `{v['kind']}/{v['id']}` `{v['tag']}` `{v['asset']}`: sha256 `{v['sha256']}`, {v['bytes']:,} bytes"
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
            "This pull request changes files outside `entries/`, `pending/` and `removed.json`, so the review below was "
            "written by the pull request's own code. The pin above wasn't."
        )

    return "\n\n".join(blocks) + "\n"
