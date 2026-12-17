"""The published folder: the lock, rox's reports and the previews. A package's file stays on its forge, held to the hash here."""

import hashlib
import json
import re
import shutil
from pathlib import Path

from . import kinds
from .entries import Refused


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_name(package_id, version, sha256, kind):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", version).strip("-.")[:32] or "v"
    return f"{package_id}-{slug}-{sha256[:12]}.{kinds.of(kind).ext}"


class Store:
    def __init__(self, root):
        self.root = Path(root)
        lock = self.root / "lock.json"
        self.lock = json.loads(lock.read_text(encoding="utf-8")) if lock.exists() else {"packages": {}}

    @property
    def packages(self):
        return self.lock["packages"]

    def report(self, name):
        return json.loads((self.root / "reports" / f"{name}.json").read_text(encoding="utf-8"))

    def previews_dir(self, kind, package_id, sha256):
        return self.root / "previews" / kind / package_id / sha256[:12]

    def verify(self):
        problems = []

        for name, package in self.packages.items():
            # Pins, adopt and the site trust the key's kind, so it has to be the kind recorded inside.
            if kinds.split(name) is None or kinds.split(name)[0] != package["kind"]:
                problems.append(f"{name}: the lock files a {package['kind']} under this name, which isn't <kind>/<id> for it")
                continue

            for version in package["versions"]:
                file = version["file"]
                if not (self.root / "reports" / f"{file}.json").is_file():
                    problems.append(f"{name} {version['version']}: rox's report for {file} is gone")
                if kinds.of_file(file) != kinds.of(package["kind"]):
                    problems.append(
                        f"{name} {version['version']}: {file} isn't a .{kinds.of(package['kind']).ext}, "
                        f"and rox drops a {package['kind']} whose file is another kind's"
                    )

        return problems

    def add(self, kind, package_id, source, version, report, previews):
        name = kinds.package(kind, package_id)
        reports = self.root / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        kept = reports / f"{version['file']}.json"
        if kept.exists():
            raise Refused(f"{name}: {version['file']} is already published; a published version never changes")
        kept.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        if previews is not None and previews.is_dir():
            into = self.previews_dir(kind, package_id, version["sha256"])
            if not into.exists():
                shutil.copytree(previews, into)

        package = self.packages.setdefault(name, {"kind": kind, "source": source, "versions": []})
        package["source"] = source
        package["versions"].insert(0, version)

    def set_source(self, name, source):
        self.packages[name]["source"] = source

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.lock, indent=2, sort_keys=True) + "\n"
        tmp = self.root / "lock.json.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.root / "lock.json")
