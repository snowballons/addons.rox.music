"""The published files and the record of them.

Everything the site serves from a package lives here, under names that
carry the file's hash, so a new version is always a new file. In CI this
folder is a checkout of the `published` branch, which only the publish
workflow writes to. Locally it's any folder.

    lock.json                       what was published, and from where
    files/<id>-<version>-<hash>.<ext>
    reports/<file>.json             rox's report on the file when it was published
    previews/<id>/<hash>/<picture>  the pictures that passed rox's checks

A file is written once. Every build checks each one against the lock
before it does anything else, and a file the lock doesn't name is a
problem too.
"""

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
    """`<id>-<version>-<first 12 of the hash>.<ext>`, every part a plain
    path component rox accepts."""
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

    def path(self, name):
        return self.root / "files" / name

    def report(self, name):
        return json.loads((self.root / "reports" / f"{name}.json").read_text(encoding="utf-8"))

    def previews_dir(self, package_id, sha256):
        return self.root / "previews" / package_id / sha256[:12]

    def verify(self):
        """Every published file at the size and hash the lock gives it, and
        nothing in files/ the lock doesn't name."""
        problems = []
        named = set()

        for package_id, package in self.packages.items():
            for version in package["versions"]:
                name = version["file"]
                named.add(name)
                path = self.path(name)

                if not path.is_file():
                    problems.append(f"{package_id} {version['version']}: the published file {name} is gone")
                    continue
                if path.stat().st_size != version["bytes"] or sha256_of(path) != version["sha256"]:
                    problems.append(
                        f"{package_id} {version['version']}: the published file {name} changed after it was published"
                    )
                if not (self.root / "reports" / f"{name}.json").is_file():
                    problems.append(f"{package_id} {version['version']}: rox's report for {name} is gone")
                if kinds.of_file(name) != kinds.of(package["kind"]):
                    problems.append(
                        f"{package_id} {version['version']}: {name} isn't a .{kinds.of(package['kind']).ext}, "
                        f"and rox drops a {package['kind']} whose file is another kind's"
                    )

        files = self.root / "files"
        if files.is_dir():
            for path in sorted(files.iterdir()):
                if path.name not in named:
                    problems.append(f"files/{path.name} is in the published folder and the lock doesn't name it")

        return problems

    def add(self, package_id, kind, source, version, source_file, report, previews):
        """One new version, newest first. Refused if its name is taken."""
        target = self.path(version["file"])
        if target.exists():
            raise Refused(f"{package_id}: {version['file']} is already published; a published file never changes")

        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_file, target)

        reports = self.root / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / f"{version['file']}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        if previews is not None and previews.is_dir():
            into = self.previews_dir(package_id, version["sha256"])
            if not into.exists():
                shutil.copytree(previews, into)

        package = self.packages.setdefault(package_id, {"kind": kind, "source": source, "versions": []})
        package["source"] = source
        package["versions"].insert(0, version)

    def set_source(self, package_id, source):
        self.packages[package_id]["source"] = source

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self.lock, indent=2, sort_keys=True) + "\n"
        tmp = self.root / "lock.json.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(self.root / "lock.json")
