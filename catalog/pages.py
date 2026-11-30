"""The pages people read: the listing, a page per package, and the not-found page."""

import html
from pathlib import Path

from . import kinds

STATIC = Path(__file__).parent / "static"

MAIN_SITE = "https://rox.music"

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

# Every page shows text and links that came from someone else's package. Nothing
# inline runs and nothing loads from another origin, so text that got past the
# escaping still can't do anything.
POLICY = (
    "default-src 'none'; img-src 'self'; style-src 'self'; script-src 'self'; "
    "base-uri 'none'; form-action 'none'"
)

e = html.escape


def package_path(kind, package_id):
    return f"p/{kind}/{package_id}/"


def install_link(kind, package_id):
    return f"rox://install/{kind}/{package_id}"


# ── The frame ──

def frame(config, root, title, description, body, script=False):
    repo = e(config.repository)
    nav = "".join(f'<a href="{root}#{kind}">{e(label)}</a>' for kind, label, _ in KINDS)
    tag = f'\n<script src="{root}assets/site.js" defer></script>' if script else ""

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<meta name="description" content="{e(description)}">
<title>{e(title)}</title>
<link rel="stylesheet" href="{root}assets/site.css">{tag}
</head>
<body>
<header class="top">
<div class="bar">
<a class="brand" href="{MAIN_SITE}">rox</a>
<a class="here" href="{root}">Catalogue</a>
<nav>{nav}<a href="{root}#add">Add yours</a><a href="{repo}">Repository</a></nav>
</div>
</header>
<main>
{body}
</main>
<footer>
<p>Every file here was reviewed before it was listed, and belongs to its author.</p>
<p><a href="{MAIN_SITE}">rox.music</a> <a href="{repo}">The catalogue's repository</a></p>
</footer>
</body>
</html>
"""


# ── The listing ──

def listing_page(config, listing):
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

    # Hidden until the script takes it over, so a browser without one shows no dead controls.
    chips = '<button type="button" data-kind="" aria-pressed="true">All</button>' + "".join(
        f'<button type="button" data-kind="{kind}" aria-pressed="false">{e(label)}</button>' for kind, label, _ in KINDS
    )
    find = (
        '<div class="find" hidden>'
        '<input type="search" id="q" placeholder="Search the catalogue" aria-label="Search the catalogue">'
        f'<div class="chips">{chips}</div>'
        '<p class="count muted" aria-live="polite"></p>'
        "</div>"
    )

    repo = e(config.repository)
    body = f"""<h1>{e(config.title)}</h1>
<p class="lead">Workspaces, renderers, plugins and objects for rox, the music player. Every file here was reviewed before it was listed. Install opens the package in rox.</p>
{find}
{"".join(sections)}
<section id="add"><h2>Getting something in</h2>
<ol>
<li>Attach the package's file to a release in your own repository: {files_words()}.</li>
<li>Add <code>entries/&lt;kind&gt;/&lt;id&gt;.json</code> naming that release, in a pull request to <a href="{repo}">the catalogue's repository</a>.</li>
<li>A maintainer reviews the check's report and merges it.</li>
</ol>
<p>The rules are in CONTRIBUTING.md in the repository.</p>
</section>"""

    description = "Reviewed workspaces, renderers, plugins and objects for rox, the music player."
    return frame(config, "", config.title, description, body, script=True)


def card(summary, record, repo, report):
    package_id, kind = summary["id"], summary["kind"]
    page = e(package_path(kind, package_id))
    preview = summary.get("preview")
    picture = f'<img src="v1/{e(preview)}" alt="" loading="lazy">' if preview else '<div class="none"></div>'
    mark = f'<span class="mark">{MARK}</span>' if summary.get("sandbox") == "unconfined" else ""

    details = runs_words(report)
    if summary.get("platforms"):
        details.append("Builds for " + ", ".join(PLATFORMS.get(p, p) for p in summary["platforms"]) + ".")
    detail = "".join(f'<div class="meta">{e(line)}</div>' for line in details)

    links = [
        f'<a href="{e(install_link(kind, package_id))}">Install</a>',
        f'<a href="{page}">Details</a>',
        f'<a href="{e(repo)}">Source</a>',
    ]
    if record.get("homepage"):
        links.append(f'<a href="{e(record["homepage"])}">Homepage</a>')

    words = [summary["name"], summary["summary"], summary.get("author", ""), package_id, *summary.get("tags", [])]
    text = e(" ".join(words).lower())

    return (
        f'<article class="card" id="{e(kind)}-{e(package_id)}" data-kind="{e(kind)}" data-text="{text}">'
        f'<a class="shot" href="{page}" tabindex="-1" aria-hidden="true">{picture}</a><div class="body">'
        f'<h3><a href="{page}">{e(summary["name"])}</a></h3><div class="meta">{e(byline(summary))}</div>{mark}'
        f'<p>{e(summary["summary"])}</p>{detail}<div class="links">{"".join(links)}</div></div></article>'
    )


MARK = "Runs outside the sandbox, with your permissions"


def byline(summary):
    line = summary["latest"]["version"]
    if summary.get("author"):
        line = f"by {summary['author']}, {line}"
    if summary.get("sandbox") == "unconfined":
        line = f"{summary['kind'].capitalize()} {line}"
    return line


# ── A package's page ──

def package_page(config, summary, record, repo, report, listed):
    root = "../../../"
    package_id = summary["id"]
    kind = summary["kind"]
    section = next(label for name, label, _ in KINDS if name == kind)
    latest = record["versions"][0]

    facts = [kind.capitalize()]
    if summary.get("author"):
        facts.append(f"by {summary['author']}")
    facts.append(f"version {latest['version']}")
    if summary.get("license"):
        facts.append(summary["license"])

    mark = f'<p><span class="mark">{MARK}</span></p>' if summary.get("sandbox") == "unconfined" else ""
    tags = "".join(f'<span class="tag">{e(tag)}</span>' for tag in summary.get("tags", []))

    parts = [
        f'<p class="crumb"><a href="{root}">Catalogue</a> / <a href="{root}#{kind}">{e(section)}</a></p>',
        f"<h1>{e(summary['name'])}</h1>",
        f'<p class="muted">{e(", ".join(facts))}</p>',
        mark,
        f'<p class="lead">{e(summary["summary"])}</p>',
        f'<p class="tags">{tags}</p>' if tags else "",
        '<p class="actions">'
        f'<a class="button" href="{e(install_link(kind, package_id))}">Install in rox</a>'
        f'<a href="{root}v1/{e(latest["file"])}" download>Download the file</a>'
        f'<span class="muted">{e(size(latest["bytes"]))}</span></p>',
        f'<p class="muted">Install opens rox\'s Catalog on this package and needs rox {e(latest["min_rox"])} or newer. '
        f'Without rox, <a href="{MAIN_SITE}">get it from rox.music</a>.</p>',
        gallery(record, root),
        prose(record.get("description", "")),
        reach(report, summary, listed, root),
        versions(record, root),
        links(record, repo),
    ]

    title = f"{summary['name']} - {config.title}"
    return frame(config, root, title, summary["summary"], "\n".join(part for part in parts if part))


def gallery(record, root):
    figures = []
    for picture in record.get("previews", []):
        caption = picture.get("caption", "")
        source = f'{root}v1/{e(picture["file"])}'
        words = f"<figcaption>{e(caption)}</figcaption>" if caption else ""
        figures.append(
            f'<figure><a href="{source}"><img src="{source}" alt="{e(caption)}" loading="lazy"></a>{words}</figure>'
        )
    return f'<div class="gallery">{"".join(figures)}</div>' if figures else ""


def prose(text):
    blocks = [block.strip() for block in text.replace("\r\n", "\n").split("\n\n")]
    return "".join(f"<p>{e(block)}</p>" for block in blocks if block)


def reach(report, summary, listed, root):
    lines = [e(line) for line in runs_words(report)]

    if summary.get("platforms"):
        lines.append(e("Builds for " + ", ".join(PLATFORMS.get(p, p) for p in summary["platforms"]) + "."))

    needs = summary["latest"].get("requires", [])
    if needs:
        named = [
            f'<a href="{root}{e(package_path(*kinds.split(need)))}">{e(need)}</a>' if need in listed
            else f"<code>{e(need)}</code>"
            for need in needs
        ]
        lines.append("Needs " + ", ".join(named) + ". rox says when one is missing and offers to find it.")

    if not lines:
        return ""
    items = "".join(f"<li>{line}</li>" for line in lines)
    return f'<section><h2>What it needs</h2><ul class="plain">{items}</ul></section>'


def versions(record, root):
    rows = []
    for version in record["versions"]:
        notes = e(version.get("notes", ""))
        rows.append(
            f'<tr><td><a href="{root}v1/{e(version["file"])}" download>{e(version["version"])}</a></td>'
            f'<td>{e(version["published"])}</td><td>{e(size(version["bytes"]))}</td>'
            f'<td>{e(version["min_rox"])}</td><td>{notes}</td></tr>'
            f'<tr class="sum"><td colspan="5"><code>sha256 {e(version["sha256"])}</code></td></tr>'
        )
    head = "<tr><th>Version</th><th>Published</th><th>Size</th><th>Needs rox</th><th>Notes</th></tr>"
    return f'<section><h2>Versions</h2><div class="scroll"><table>{head}{"".join(rows)}</table></div></section>'


def links(record, repo):
    out = [f'<a href="{e(repo)}">Source</a>']
    if record.get("homepage"):
        out.append(f'<a href="{e(record["homepage"])}">Homepage</a>')
    return f'<p class="links">{"".join(out)}</p>'


def size(count):
    if count < 1024:
        return f"{count} bytes"
    if count < 1024 * 1024:
        return f"{count / 1024:.0f} KB"
    return f"{count / (1024 * 1024):.1f} MB"


# ── Not found ──

def missing_page(config):
    # Served for any path, so its links can't be relative.
    body = (
        "<h1>Nothing here</h1>"
        '<p class="lead">This page isn\'t in the catalogue. A package that was listed may have been taken down.</p>'
        '<p><a href="/">Back to the catalogue</a></p>'
    )
    return frame(config, "/", f"Not found - {config.title}", "This page isn't in the catalogue.", body)


# ── Words ──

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
