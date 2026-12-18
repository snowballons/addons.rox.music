"""The pages people read: the listing, a page per package, and the not-found page."""

import html
import json
from pathlib import Path
from urllib.parse import urlencode

from . import icons, kinds

STATIC = Path(__file__).parent / "static"

MAIN_SITE = "https://rox.music"

KINDS = [
    ("workspace", "Workspaces", "Looks for the whole window."),
    ("renderer", "Renderers", "Visuals for a panel, a canvas or the backdrop."),
    ("plugin", "Plugins", "Music sources, lyrics and metadata from other services."),
]

LOOSE = (
    "Outside the sandbox",
    "Renderers and plugins that run with your permissions. They can read your files and use the network.",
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

SYSTEMS = {"linux": "Linux", "macos": "macOS", "windows": "Windows"}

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

def frame(config, root, title, description, body):
    repo = e(config.repository)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark light">
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<meta name="description" content="{e(description)}">
<meta name="theme-color" content="#121212" media="(prefers-color-scheme: dark)">
<meta name="theme-color" content="#ededed" media="(prefers-color-scheme: light)">
<title>{e(title)}</title>
<link rel="icon" href="{root}assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="{root}assets/site.css">
<script src="{root}assets/site.js" defer></script>
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top">
<div class="shell bar">
<div class="names">
<a class="brand" href="{MAIN_SITE}" aria-label="rox.music">{icons.logo()}<span>rox</span></a>
<a class="here" href="{root}">Add-ons</a>
</div>
<nav aria-label="Add-ons"><a href="{e(guide(config))}" data-opens="add">Add yours</a>
<a class="gh" href="{repo}" aria-label="The add-ons repository on GitHub">{icons.github()}<span class="gh-label">GitHub</span></a></nav>
</div>
</header>
<main id="main" class="shell">
{body}
</main>
<footer>
<div class="shell">
<nav aria-label="Footer"><a href="{MAIN_SITE}">{icons.logo()}rox.music</a>
<a href="{repo}">{icons.github()}The add-ons repository</a></nav>
</div>
</footer>
{add_dialog(config)}
</body>
</html>
"""


# ── Add yours ──

IMMUTABLE = (
    "https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/"
    "establish-provenance-and-integrity/prevent-release-changes"
)


def guide(config):
    return f"{config.repository}/blob/main/CONTRIBUTING.md"


def entry_link(config, kind):
    """GitHub's new-file page with an entry of this kind started in it."""
    package_id = f"your-name-my-{kind}"
    entry = {
        "$schema": "../../schema/entry.schema.json",
        "id": package_id,
        "kind": kind,
        "name": f"My {kind}",
        "summary": "One line about it",
        "source": "github:your-name/your-repository",
        "versions": [{"tag": "v1.0.0", "asset": f"{package_id}.{kinds.of(kind).ext}"}],
    }
    asked = {
        "filename": f"entries/{kind}/{package_id}.json",
        "value": json.dumps(entry, indent=2) + "\n",
    }
    return f"{config.repository}/new/main?{urlencode(asked)}"


# The script opens this. Without one, "Add yours" goes to the guide on GitHub.
def add_dialog(config):
    files = [f"<code>.{kind.ext}</code>" for kind in kinds.KINDS.values()]
    starts = "".join(
        f'<a href="{e(entry_link(config, kind.name))}">{icons.kind(kind.name)}{kind.name.capitalize()}</a>'
        for kind in kinds.KINDS.values()
    )

    return f"""<dialog id="add" aria-labelledby="add-title">
<div class="dialog-head"><h2 id="add-title">Add yours</h2>
<button type="button" class="close" aria-label="Close">{icons.icon("x")}</button></div>
<ol class="steps">
<li><h3>Release your file</h3>
<p>Attach the {", ".join(files[:-1])} or {files[-1]} to a release in your own repository. On GitHub, turn on <a href="{IMMUTABLE}">immutable releases</a> first.</p></li>
<li><h3>Fill in an entry</h3>
<p>Pick what you're adding. It opens on GitHub with the entry started.</p>
<div class="starts">{starts}</div></li>
<li><h3>Open the pull request</h3>
<p>GitHub offers it when you save the file. A check runs rox on your package and posts what it finds.</p></li>
</ol>
<p class="dialog-foot"><a href="{e(guide(config))}">{icons.icon("file-text")}Read the full guide</a></p>
</dialog>"""


# ── The listing ──

def listing_page(config, listing):
    confined = [listed for listed in listing if listed[0].get("sandbox") != "unconfined"]
    loose = [listed for listed in listing if listed[0].get("sandbox") == "unconfined"]

    sections = [
        section(kind, icons.kind(kind), title, blurb, [listed for listed in confined if listed[0]["kind"] == kind])
        for kind, title, blurb in KINDS
    ]
    if loose:
        sections.append(section("unconfined", icons.icon("shield-off"), *LOOSE, loose))

    # Hidden until the script takes it over, so a browser without one shows no dead controls.
    chips = '<button type="button" data-kind="" aria-pressed="true">All</button>' + "".join(
        f'<button type="button" data-kind="{kind}" aria-pressed="false">{icons.kind(kind)}{e(label)}</button>'
        for kind, label, _ in KINDS
    )
    find = (
        '<div class="find" hidden>'
        f'<div class="search">{icons.icon("search")}'
        '<input type="search" id="q" placeholder="Search add-ons" aria-label="Search add-ons"></div>'
        f'<div class="chips">{chips}</div>'
        '<p class="count muted" aria-live="polite"></p>'
        "</div>"
    )

    body = f"""{hero(config, listing)}
{find}
<div class="sections">{"".join(sections)}</div>"""

    description = "Workspaces, renderers and plugins for rox, the music player."
    return frame(config, "", config.title, description, body)


# Up to three previews fan out beside the words, one from each kind where there is one.
def hero(config, listing):
    shown, kinds_seen = [], set()
    for summary, *_ in listing:
        if summary.get("preview") and summary["kind"] not in kinds_seen:
            kinds_seen.add(summary["kind"])
            shown.append(summary["preview"])
    for summary, *_ in listing:
        if len(shown) == 3:
            break
        if summary.get("preview") and summary["preview"] not in shown:
            shown.append(summary["preview"])

    shots = "".join(f'<img src="v1/{e(preview)}" alt="" loading="lazy">' for preview in shown[:3])
    fan = f'<div class="fan fan-{len(shown[:3])}" aria-hidden="true">{shots}</div>' if shots else ""

    return f"""<section class="hero">
<div class="hero-words">
<h1>Add-ons</h1>
<p class="lead">Workspaces, renderers and plugins for <a href="{MAIN_SITE}">rox</a>.</p>
<p class="actions"><a class="button" href="{e(guide(config))}" data-opens="add">{icons.icon("package-plus")}Add yours</a>
<a href="{MAIN_SITE}">Get rox</a></p>
</div>
{fan}
</section>"""


def section(name, mark, title, blurb, listed):
    cards = "".join(card(*one) for one in listed)
    return (
        f'<section id="{name}"><h2>{mark}{e(title)}</h2><p class="muted">{e(blurb)}</p>'
        f'<div class="grid">{cards}</div></section>'
    )


def card(summary, record, repo, report):
    package_id, kind = summary["id"], summary["kind"]
    page = e(package_path(kind, package_id))
    preview = summary.get("preview")
    picture = f'<img src="v1/{e(preview)}" alt="" loading="lazy">' if preview else '<div class="none"></div>'
    mark = loose_mark() if summary.get("sandbox") == "unconfined" else ""

    # What a package runs with and needs is on its page. A card only marks one outside the sandbox.
    runs_on = systems_of(summary)
    detail = f'<div class="meta">{e(counts)}</div>' if (counts := counts_words(summary)) else ""

    links = [
        f'<a class="install" href="{e(install_link(kind, package_id))}">{icons.icon("download")}Install</a>',
        f'<a href="{page}">{icons.icon("info")}Details</a>',
        *outward(record, repo),
    ]

    words = [summary["name"], summary["summary"], summary.get("author", ""), package_id, *summary.get("tags", []),
             *(name for _, name in runs_on)]
    text = e(" ".join(words).lower())

    return (
        f'<article class="card" id="{e(kind)}-{e(package_id)}" data-kind="{e(kind)}" data-text="{text}">'
        f'<a class="shot" href="{page}" tabindex="-1" aria-hidden="true">{picture}</a><div class="body">'
        f'<h3><a href="{page}">{e(summary["name"])}</a></h3><div class="meta">{e(byline(summary))}</div>{mark}'
        f'<p class="tagline">{e(summary["summary"])}</p>{detail}{systems_row(runs_on)}<div class="links">{"".join(links)}</div></div></article>'
    )


MARK = "Runs outside the sandbox, with your permissions"


def loose_mark():
    return f'<span class="mark">{icons.icon("shield-off")}{MARK}</span>'


# A card names each system once, whatever its processors. The package's page names those too.
def systems_of(summary):
    found = dict.fromkeys(key.partition("-")[0] for key in summary.get("platforms", []))
    return [(system, SYSTEMS.get(system, system)) for system in found]


def platforms_of(summary):
    return [(key.partition("-")[0], PLATFORMS.get(key, key)) for key in summary.get("platforms", [])]


def systems_row(runs_on):
    if not runs_on:
        return ""

    items = "".join(f"<li>{icons.system(system)}{e(name)}</li>" for system, name in runs_on)
    return f'<ul class="systems" aria-label="Runs on">{items}</ul>'


def outward(record, repo):
    out = [f'<a href="{e(repo)}">{icons.source(repo)}Source</a>']
    if record.get("homepage"):
        out.append(f'<a href="{e(record["homepage"])}">{icons.icon("globe")}Homepage</a>')
    return out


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

    if counts := counts_words(summary):
        facts.append(counts)

    mark = f"<p>{loose_mark()}</p>" if summary.get("sandbox") == "unconfined" else ""
    tags = "".join(f'<span class="tag">{e(tag)}</span>' for tag in summary.get("tags", []))

    parts = [
        f'<p class="crumb"><a href="{root}">Add-ons</a> / <a href="{root}#{kind}">{e(section)}</a></p>',
        f"<h1>{e(summary['name'])}</h1>",
        f'<p class="muted facts">{icons.kind(kind)}{e(", ".join(facts))}</p>',
        mark,
        f'<p class="tagline">{e(summary["summary"])}</p>',
        systems_row(platforms_of(summary)),
        f'<p class="tags">{tags}</p>' if tags else "",
        '<p class="actions">'
        f'<a class="button" href="{e(install_link(kind, package_id))}">{icons.icon("download")}Install in rox</a>'
        f'<a href="{e(latest["file"])}" download>{icons.icon("file-down")}Download the file</a>'
        f'<span class="muted">{e(size(latest["bytes"]))}</span></p>',
        f'<p class="muted">Needs rox {e(latest["min_rox"])} or newer. <a href="{MAIN_SITE}">Get rox</a></p>',
        gallery(record, root),
        about(record, summary),
        reach(report, summary, listed, root),
        versions(record),
        links(record, repo),
    ]

    title = f"{summary['name']} - {config.title}"
    return frame(config, root, title, summary["summary"], "\n".join(part for part in parts if part))


CURRENT = ' aria-current="true"'


# The first picture shows large, with the rest as thumbnails under it. The script swaps a
# thumbnail into the large view. Without it, a thumbnail opens its picture.
def gallery(record, root):
    pictures = [
        (f'{root}v1/{e(picture["file"])}', e(picture.get("caption", "")))
        for picture in record.get("previews", [])
    ]
    if not pictures:
        return ""

    first, caption = pictures[0]
    stage = (
        f'<figure class="stage"><a href="{first}"><img src="{first}" alt="{caption}"></a>'
        f"<figcaption>{caption}</figcaption></figure>"
    )
    if len(pictures) == 1:
        return f'<div class="gallery">{stage}</div>'

    thumbs = "".join(
        f'<li><a href="{source}" data-caption="{words}"{CURRENT if ix == 0 else ""}>'
        f'<img src="{source}" alt="{words}" loading="lazy"></a></li>'
        for ix, (source, words) in enumerate(pictures)
    )
    return f'<div class="gallery">{stage}<ul class="thumbs" aria-label="Pictures">{thumbs}</ul></div>'


def about(record, summary):
    description = record.get("description", "")

    # A manifest often describes itself in the entry's own sentence, and the lead already said it.
    if description.strip() == summary["summary"].strip():
        return ""

    return prose(description)


def prose(text):
    blocks = [block.strip() for block in text.replace("\r\n", "\n").split("\n\n")]
    return "".join(f"<p>{e(block)}</p>" for block in blocks if block)


def reach(report, summary, listed, root):
    lines = [e(line) for line in runs_words(report)]

    needs = summary["latest"].get("requires", [])
    if needs:
        named = [
            f'<a href="{root}{e(package_path(*kinds.split(need)))}">{e(need)}</a>' if need in listed
            else f"<code>{e(need)}</code>"
            for need in needs
        ]
        lines.append("Needs " + ", ".join(named) + ". rox offers to find any that are missing.")

    if not lines:
        return ""
    items = "".join(f"<li>{line}</li>" for line in lines)
    return f'<section><h2>What it needs</h2><ul class="plain">{items}</ul></section>'


def versions(record):
    rows = []
    for version in record["versions"]:
        notes = e(version.get("notes", ""))
        rows.append(
            f'<tr><td><a href="{e(version["file"])}" download>{e(version["version"])}</a></td>'
            f'<td>{e(version["published"])}</td><td>{e(size(version["bytes"]))}</td>'
            f'<td>{e(version["min_rox"])}</td><td>{notes}</td></tr>'
            f'<tr class="sum"><td colspan="5"><code>sha256 {e(version["sha256"])}</code></td></tr>'
        )
    head = "<tr><th>Version</th><th>Published</th><th>Size</th><th>Needs rox</th><th>Notes</th></tr>"
    return f'<section><h2>Versions</h2><div class="scroll"><table>{head}{"".join(rows)}</table></div></section>'


def links(record, repo):
    return f'<p class="links">{"".join(outward(record, repo))}</p>'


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
        '<p class="lead">There\'s no add-on at this address. It may have been taken down.</p>'
        f'<p><a class="back" href="/">{icons.icon("arrow-left")}Back to Add-ons</a></p>'
    )
    return frame(config, "/", f"Not found - {config.title}", "There's no add-on at this address.", body)


# ── Words ──

def counts_words(summary):
    words = []
    for field, one, many in (("downloads", "download", "downloads"), ("stars", "star", "stars")):
        if count := summary.get(field):
            words.append(f"{count:,} {one if count == 1 else many}")
    return ", ".join(words)


def runs_words(report):
    if not kinds.runs(report):
        return []

    lines = []
    if report.get("sandboxed"):
        reach = []
        hosts = report.get("hosts") if isinstance(report.get("hosts"), list) else []
        if "network" in report.get("asks", []) and hosts:
            reach.append("connects to " + ", ".join(hosts))
        elif "network" in report.get("asks", []):
            reach.append("uses the network")
        folders = [FOLDERS.get(f, f) for f in report.get("folders", [])]
        if folders:
            reach.append("reads " + " and ".join(folders))
        lines.append("Runs in rox's sandbox" + (", " + ", ".join(reach) if reach else "") + ".")

    if report.get("programs"):
        lines.append("Needs " + ", ".join(report["programs"]) + " installed.")
    return lines
