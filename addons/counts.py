"""Stars and downloads, as GitHub last gave them. They sit beside the lock, and nothing about a package depends on them."""

import json
from pathlib import Path

from . import github
from .entries import Refused
from .fetch import Missing


def path(root):
    return Path(root) / "counts.json"


def load(root):
    file = path(root)
    return json.loads(file.read_text(encoding="utf-8"))["packages"] if file.exists() else {}


def number(value):
    return value if type(value) is int and value >= 0 else None


def refresh(config, entries, store, stamp, loopback=False):
    before, now, warnings = load(store.root), {}, []

    for name, package in sorted(store.packages.items()):
        source = package["source"]
        if name not in entries or not github.api_of(config.forges, source):
            continue

        try:
            stars = number(github.stars(config.forges, source, loopback))
            downloads = total(config, source, package["versions"], loopback)
        except Refused as e:
            # An answer that didn't come leaves the last one standing.
            warnings.append(f"{name}: {e}")
            if name in before:
                now[name] = before[name]
            continue

        counts = {"stars": stars, "downloads": downloads}
        now[name] = {field: count for field, count in counts.items() if count is not None}

    path(store.root).write_text(
        json.dumps({"refreshed": stamp, "packages": now}, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return warnings


def total(config, source, versions, loopback):
    counts = []
    for version in versions:
        try:
            counts.append(number(github.downloads(config.forges, source, version["tag"], version["asset"], loopback)))
        except Missing:
            continue

    counts = [count for count in counts if count is not None]
    return sum(counts) if counts else None
