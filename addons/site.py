"""The site: the v1/ layout rox's add-ons client in rox-net parses, and the pages for people."""

import json
import re
import shutil
from pathlib import Path

from . import counts, kinds, pages
from .fetch import linked, repository_url

PLAIN_PART = re.compile(r"^[A-Za-z0-9._-]+$")


def plain(rel):
    parts = rel.split("/")
    return 0 < len(rel) <= 255 and all(PLAIN_PART.match(p) and p not in (".", "..") for p in parts)


def platforms_of(report):
    builds = (report.get("entry") or {}).get("native")
    return sorted(builds) if isinstance(builds, dict) else None


def build_site(config, entries, store, out):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    v1 = out / "v1"
    for sub in ("packages", "previews"):
        (v1 / sub).mkdir(parents=True)

    index, listing, stamps = [], [], []
    counted = counts.load(store.root)

    for name, entry in sorted(entries.items()):
        locked = store.packages.get(name)
        if not locked:
            continue

        kind, package_id = entry.kind, entry.id

        versions = locked["versions"]
        latest = versions[0]
        report = store.report(latest["file"])
        notes = {version["tag"]: version.get("notes", "") for version in entry.versions}

        for version in versions:
            stamps.append(version["published"])

        previews = copy_previews(store, kind, package_id, latest["sha256"], report, v1)
        summary = {
            "id": package_id,
            "kind": kind,
            "name": entry.data["name"],
            "author": report.get("author", ""),
            "summary": entry.data["summary"],
            "tags": entry.data.get("tags", []),
            "license": report.get("license", ""),
        }
        if previews:
            summary["preview"] = previews[0]["file"]
        summary["latest"] = {
            "version": latest["version"],
            "file": linked(config.forges, locked["source"], latest),
            "bytes": latest["bytes"],
            "sha256": latest["sha256"],
            "min_rox": latest["min_rox"],
        }
        if report.get("requires"):
            summary["latest"]["requires"] = report["requires"]
        summary["source"] = locked["source"]
        summary["source_url"] = repository_url(config.forges, locked["source"])
        summary.update(counted.get(name, {}))
        if kinds.runs(report):
            summary.update(runs(report))
            platforms = platforms_of(report) or sorted(entry.data.get("platforms", []))
            if platforms:
                summary["platforms"] = platforms
            unstable = {key: note for key, note in sorted(entry.data.get("unstable", {}).items()) if key in platforms}
            if unstable:
                summary["unstable"] = unstable
        index.append(summary)

        record = {
            "id": package_id,
            "description": report.get("description", ""),
            "homepage": entry.data.get("homepage") or website(report),
            "previews": previews,
            "versions": [
                {
                    "version": version["version"],
                    "published": version["published"][:10],
                    "file": linked(config.forges, locked["source"], version),
                    "bytes": version["bytes"],
                    "sha256": version["sha256"],
                    "min_rox": version["min_rox"],
                    "notes": notes.get(version["tag"], ""),
                }
                for version in versions
            ],
        }
        (v1 / "packages" / kind).mkdir(exist_ok=True)
        write_json(v1 / "packages" / kind / f"{package_id}.json", record)
        listing.append((summary, record, repository_url(config.forges, locked["source"]), report))

    generated = max(stamps) if stamps else "1970-01-01T00:00:00Z"
    write_json(v1 / "index.json", {"version": 1, "generated": generated, "packages": index})

    write_pages(config, listing, out)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    host = config.origin.split("://", 1)[1]
    (out / "CNAME").write_text(host + "\n", encoding="utf-8")

    return index


def write_pages(config, listing, out):
    (out / "index.html").write_text(pages.listing_page(config, listing), encoding="utf-8")
    (out / "404.html").write_text(pages.missing_page(config), encoding="utf-8")

    listed = {kinds.package(summary["kind"], summary["id"]) for summary, _, _, _ in listing}
    for summary, record, repo, report in listing:
        folder = out / pages.package_path(summary["kind"], summary["id"])
        folder.mkdir(parents=True)
        page = pages.package_page(config, summary, record, repo, report, listed)
        (folder / "index.html").write_text(page, encoding="utf-8")

    assets = out / "assets"
    assets.mkdir()
    for name in ("site.css", "site.js", "favicon.svg", "icons-license.txt"):
        shutil.copyfile(pages.STATIC / name, assets / name)
    shutil.copytree(pages.STATIC / "fonts", assets / "fonts")


def runs(report):
    out = {"sandbox": "sandboxed" if report.get("sandboxed") else "unconfined"}

    asks = {}
    if out["sandbox"] == "sandboxed":
        if "network" in report.get("asks", []):
            asks["network"] = True
            hosts = report.get("hosts")
            if isinstance(hosts, list) and hosts:
                asks["hosts"] = hosts
        if report.get("folders"):
            asks["read"] = report["folders"]
    if asks:
        out["asks"] = asks

    if report.get("programs"):
        out["programs"] = report["programs"]
    return out


def website(report):
    site = report.get("website", "")
    return site if site.startswith("https://") else ""


def copy_previews(store, kind, package_id, sha256, report, v1):
    folder = store.previews_dir(kind, package_id, sha256)
    out = []

    for picture in report.get("previews", []):
        leaf = picture["file"].removeprefix("previews/")
        source = folder / leaf
        if not plain(leaf) or source.is_symlink() or not source.is_file():
            continue

        rel = f"previews/{kind}/{package_id}/{sha256[:12]}/{leaf}"
        target = v1 / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

        shown = {"file": rel}
        if picture.get("caption"):
            shown["caption"] = picture["caption"]
        if picture.get("theme"):
            shown["theme"] = picture["theme"]
        out.append(shown)

    return out


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
