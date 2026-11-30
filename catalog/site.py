"""The site: the v1/ layout rox's client parses (rox-net/src/sources/catalog.rs), and a page for people."""

import html
import json
import re
import shutil
from pathlib import Path

from . import kinds
from .fetch import repository_url

KINDS = [
    ("workspace", "Workspaces", "Looks for the whole window."),
    ("renderer", "Renderers", "Programs that draw into a panel, a canvas or the backdrop."),
    ("plugin", "Plugins", "Sources and providers that run as programs of their own."),
    ("object", "Objects", "Pieces to place on a canvas."),
]

LOOSE = (
    "Renderers and plugins that run with your permissions",
    "These run outside rox's sandbox and can reach everything you can. A maintainer allowed each one.",
)

FOLDERS = {
    "library": "your music library", "music": "your Music folder", "pictures": "your Pictures folder",
    "videos": "your Videos folder", "documents": "your Documents folder", "downloads": "your Downloads folder",
}

PLATFORMS = {
    "linux-x86_64": "Linux (x86-64)", "linux-aarch64": "Linux (ARM)",
    "macos-x86_64": "macOS (Intel)", "macos-aarch64": "macOS (Apple silicon)",
    "windows-x86_64": "Windows (x86-64)", "windows-aarch64": "Windows (ARM)",
}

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
    for sub in ("files", "packages", "previews"):
        (v1 / sub).mkdir(parents=True)

    index, listing, stamps = [], [], []

    for package_id, entry in sorted(entries.items()):
        locked = store.packages.get(package_id)
        if not locked:
            continue

        versions = locked["versions"]
        latest = versions[0]
        report = store.report(latest["file"])
        notes = {version["tag"]: version.get("notes", "") for version in entry.versions}

        for version in versions:
            shutil.copyfile(store.path(version["file"]), v1 / "files" / version["file"])
            stamps.append(version["published"])

        previews = copy_previews(store, package_id, latest["sha256"], report, v1)
        summary = {
            "id": package_id,
            "kind": entry.kind,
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
            "file": f"files/{latest['file']}",
            "bytes": latest["bytes"],
            "sha256": latest["sha256"],
            "min_rox": latest["min_rox"],
        }
        if report.get("requires"):
            summary["latest"]["requires"] = report["requires"]
        summary["source"] = locked["source"]
        summary["source_url"] = repository_url(config.forges, locked["source"])
        if kinds.runs(report):
            summary.update(runs(report))
        if platforms_of(report):
            summary["platforms"] = platforms_of(report)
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
                    "file": f"files/{version['file']}",
                    "bytes": version["bytes"],
                    "sha256": version["sha256"],
                    "min_rox": version["min_rox"],
                    "notes": notes.get(version["tag"], ""),
                }
                for version in versions
            ],
        }
        write_json(v1 / "packages" / f"{package_id}.json", record)
        listing.append((summary, record, repository_url(config.forges, locked["source"]), report))

    generated = max(stamps) if stamps else "1970-01-01T00:00:00Z"
    write_json(v1 / "index.json", {"version": 1, "generated": generated, "packages": index})

    (out / "index.html").write_text(page(config, listing), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    host = config.origin.split("://", 1)[1]
    (out / "CNAME").write_text(host + "\n", encoding="utf-8")

    return index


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


def copy_previews(store, package_id, sha256, report, v1):
    folder = store.previews_dir(package_id, sha256)
    out = []

    for picture in report.get("previews", []):
        leaf = picture["file"].removeprefix("previews/")
        source = folder / leaf
        if not plain(leaf) or source.is_symlink() or not source.is_file():
            continue

        rel = f"previews/{package_id}/{sha256[:12]}/{leaf}"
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


# ── The page ──

STYLE = """
:root { --bg: #f6f6f4; --card: #ffffff; --text: #1d1d1f; --muted: #5d5d63; --line: #dcdcd8; --accent: #b35c00; --warn: #a33a1e; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #141416; --card: #1d1d21; --text: #ececee; --muted: #a0a0a8; --line: #303036; --accent: #ffb300; --warn: #ff8a65; }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 1080px; margin: 0 auto; padding: 32px 16px 64px; }
h1 { font-size: 28px; margin: 0 0 8px; }
h2 { font-size: 20px; margin: 40px 0 4px; }
p { margin: 0 0 12px; }
a { color: var(--accent); }
.muted { color: var(--muted); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 16px; margin-top: 12px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }
.card img { width: 100%; aspect-ratio: 16 / 10; object-fit: cover; display: block; background: var(--line); }
.card .none { aspect-ratio: 16 / 10; background: var(--line); }
.card .body { padding: 12px; display: flex; flex-direction: column; gap: 4px; flex: 1; }
.card h3 { font-size: 16px; margin: 0; }
.card .meta { font-size: 13px; color: var(--muted); }
.card .links { margin-top: auto; padding-top: 8px; font-size: 14px; display: flex; gap: 12px; flex-wrap: wrap; }
.mark { font-size: 12px; color: var(--warn); border: 1px solid var(--warn); border-radius: 4px; padding: 0 6px; align-self: flex-start; }
ol { padding-left: 20px; }
code { font-size: 14px; }
"""


def page(config, listing):
    e = html.escape
    sections = []

    confined = [listed for listed in listing if listed[0].get("sandbox") != "unconfined"]
    loose = [listed for listed in listing if listed[0].get("sandbox") == "unconfined"]

    for kind, title, blurb in KINDS:
        cards = [card(*listed) for listed in confined if listed[0]["kind"] == kind]
        body = "\n".join(cards) if cards else '<p class="muted">Nothing listed yet.</p>'
        sections.append(
            f'<section id="{kind}"><h2>{e(title)}</h2><p class="muted">{e(blurb)}</p>'
            f'<div class="grid">\n{body}\n</div></section>'
        )

    if loose:
        body = "\n".join(card(*listed) for listed in loose)
        sections.append(
            f'<section id="unconfined"><h2>{e(LOOSE[0])}</h2><p class="muted">{e(LOOSE[1])}</p>'
            f'<div class="grid">\n{body}\n</div></section>'
        )

    repo = e(config.repository)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{e(config.title)}</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>{e(config.title)}</h1>
<p>Workspaces, renderers, plugins and objects for rox, the music player. Every file here was reviewed before it was listed. Install opens the package in rox.</p>
{"".join(sections)}
<section id="add"><h2>Getting something in</h2>
<ol>
<li>Attach the package's file to a release in your own repository: {files_words()}.</li>
<li>Add <code>entries/&lt;id&gt;.json</code> naming that release, in a pull request to <a href="{repo}">the catalogue's repository</a>.</li>
<li>A maintainer reviews the check's report and merges it.</li>
</ol>
<p>The rules are in CONTRIBUTING.md in the repository.</p>
</section>
</main>
</body>
</html>
"""


def files_words():
    words = [f"<code>.{kind.ext}</code> for {article(kind.name)} {kind.name}" for kind in kinds.KINDS.values()]
    return "a " + ", ".join(words[:-1]) + " or " + words[-1]


def article(word):
    return "an" if word[0] in "aeiou" else "a"


def runs_words(report):
    if not kinds.runs(report):
        return []

    lines = []
    if report.get("sandboxed"):
        reach = []
        hosts = report.get("hosts") if isinstance(report.get("hosts"), list) else []
        if "network" in report.get("asks", []) and hosts:
            reach.append("reaches " + ", ".join(hosts))
        elif "network" in report.get("asks", []):
            reach.append("uses the network")
        folders = [FOLDERS.get(f, f) for f in report.get("folders", [])]
        if folders:
            reach.append("reads " + " and ".join(folders))
        lines.append("Runs in rox's sandbox" + (", " + ", ".join(reach) if reach else "") + ".")

    if report.get("programs"):
        lines.append("Needs " + ", ".join(report["programs"]) + " installed.")
    return lines


def card(summary, record, repo, report):
    e = html.escape
    preview = summary.get("preview")
    picture = f'<img src="v1/{e(preview)}" alt="" loading="lazy">' if preview else '<div class="none"></div>'
    mark = '<span class="mark">Runs outside the sandbox, with your permissions</span>' if summary.get("sandbox") == "unconfined" else ""
    details = runs_words(report)
    if summary.get("platforms"):
        details.append("Builds for " + ", ".join(PLATFORMS.get(p, p) for p in summary["platforms"]) + ".")
    detail = "".join(f'<div class="meta">{e(line)}</div>' for line in details)
    homepage = record.get("homepage")
    links = [f'<a href="rox://install/{e(summary["id"])}">Install</a>', f'<a href="{e(repo)}">Source</a>']
    if homepage:
        links.append(f'<a href="{e(homepage)}">Homepage</a>')

    byline = summary["latest"]["version"]
    if summary.get("author"):
        byline = f"by {summary['author']}, {byline}"
    if summary.get("sandbox") == "unconfined":
        byline = f"{summary['kind'].capitalize()} {byline}"

    return (
        f'<article class="card" id="{e(summary["id"])}">{picture}<div class="body">'
        f'<h3>{e(summary["name"])}</h3><div class="meta">{e(byline)}</div>{mark}'
        f'<p>{e(summary["summary"])}</p>{detail}<div class="links">{"".join(links)}</div></div></article>'
    )
