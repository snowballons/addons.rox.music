"""The review a pull request gets: per changed entry, what the package is,
what it asks for in the consent card's own words, and for an update what
moved since the version people have now. Anything that widens what a
package can reach goes at the top.

Every word from a package or an entry is a stranger's. Inline it's set in
a code span and in a block it's fenced, each longer than any run of
backticks inside it. GitHub renders nothing inside either: no link, image,
mention, heading, issue reference or HTML.
"""

import re

from .fetch import repository_url
from .native import here

# A comment on a pull request holds at most 65536 characters, and the
# review workflow puts its pin above this.
LIMIT = 60000


def lit(text, table=False):
    """Stranger's text as one inline code span. In a table a pipe is
    escaped, which GitHub undoes inside the span."""
    text = re.sub(r"\s+", " ", str(text)).strip()
    if not text:
        return "none"
    if table:
        text = text.replace("|", "\\|")

    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def cell(text):
    return lit(text, table=True)


def fenced(text, lang="text"):
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{lang}\n{text}\n{fence}"


def size(n):
    return f"{n:,} bytes"


def diff(before, after):
    """What a new report holds that the older one didn't, and what it lost,
    for the lists a card's asks and sends are made of."""
    old, new = set(before or []), set(after or [])
    return sorted(new - old), sorted(old - new)


def widened(previous, report):
    """Lines for anything the new version reaches that the older didn't."""
    if previous is None:
        return []

    lines = []
    if previous.get("sandboxed") and not report.get("sandboxed"):
        lines.append("now runs outside rox's sandbox")
    elif previous.get("sandbox") != report.get("sandbox"):
        lines.append(f"sandbox moves from {lit(previous.get('sandbox'))} to {lit(report.get('sandbox'))}")

    for key, label in [("asks", "asks past the sandbox for"), ("grants", "is sent"),
                       ("folders", "reads the folder"), ("programs", "uses the program"), ("requires", "needs")]:
        added, _ = diff(previous.get(key), report.get(key))
        lines.extend(f"newly {label} {lit(item)}" for item in added)

    old = {shader["fingerprint"] for shader in previous.get("shaders", [])}
    for shader in report.get("shaders", []):
        if shader["fingerprint"] not in old:
            lines.append(f"carries a shader rox hasn't seen in it before: {lit(shader['label'])}")

    return lines


def joined(items):
    return ", ".join(cell(item) for item in items) or "none"


def facts(config, change, added):
    report = added.report
    entry = change.entry
    repo = repository_url(config.forges, entry.source)

    # The source link is built from schema-checked parts and the forge's
    # own address, so it's the build's link and not the author's.
    rows = [
        ("Source", f"[{entry.source}]({repo})"),
        ("Version", f"{cell(added.version)} from tag {cell(added.tag)}, asset {cell(added.asset)}"),
        ("File", f"{size(report['bytes'])}, unpacks to {size(report['unpacked_bytes'])} in {report['entries']} files"),
        ("sha256", f"`{report['sha256']}`"),
        ("Published as", f"`files/{added.file}`, rox {cell(added.min_rox)} or newer"),
        ("Name in the package", cell(report.get("name", ""))),
        ("Author", cell(report.get("author", ""))),
        ("Licence", cell(report.get("license", ""))),
    ]

    if report["format"] == "roxp":
        rows += [
            ("Runs", sandbox_words(report)),
            ("Asks past the sandbox", joined(report.get("asks", []))),
            ("Folders it reads", joined(report.get("folders", []))),
            ("rox sends it", joined(report.get("grants", []))),
            ("Entry", cell(entry_words(report.get("entry", {})))),
            ("Programs it declares", joined(report.get("programs", []))),
        ]
        if added.platforms:
            rows.append(("Builds", builds_words(added.platforms)))
    else:
        shaders = report.get("shaders", [])
        rows += [
            ("Shaders rox asks about", joined(s["label"] for s in shaders)),
            ("Needs", joined(report.get("requires", []))),
        ]

    pictures = [
        f"{cell(p['file'])} ({p['width']} by {p['height']}, {p['format']})" for p in report.get("previews", [])
    ]
    rows.append(("Previews", "; ".join(pictures) or "none"))

    table = ["| | |", "|---|---|"] + [f"| {key} | {value} |" for key, value in rows]
    return "\n".join(table)


def builds_words(platforms):
    checked = [p for p in platforms if p == here()]
    others = [p for p in platforms if p != here()]
    words = []
    if checked:
        words.append(f"{cell(checked[0])}, loaded by this check")
    if others:
        words.append(f"{joined(others)}: in the package with a matching header, not loaded here")
    return "; ".join(words)


def sandbox_words(report):
    """What rox's report says the package runs as, whatever its kind."""
    tier = report.get("sandbox") or "none"
    if report.get("sandboxed"):
        return f"in rox's sandbox ({lit(tier, table=True)})"
    if tier == "unconfined":
        return "outside rox's sandbox, with the user's permissions: its manifest asks for that"
    return f"outside rox's sandbox, with the user's permissions (rox reports {lit(tier, table=True)})"


def entry_words(entry):
    if "script" in entry:
        return f"{entry['script']['path']} with {entry['script']['interpreter']}"
    return ", ".join(sorted(entry.get("native", {})))


def since_section(previous, report):
    lines = []
    for key, label in [("sandbox", "Sandbox"), ("author", "Author"), ("license", "Licence")]:
        if previous.get(key) != report.get(key):
            lines.append(f"- {label}: {lit(previous.get(key, ''))} to {lit(report.get(key, ''))}")
    for key, label in [("asks", "Asks"), ("grants", "Sent"), ("folders", "Folders"), ("programs", "Programs"),
                       ("requires", "Needs")]:
        added, gone = diff(previous.get(key), report.get(key))
        if added or gone:
            moves = [f"+ {lit(item)}" for item in added] + [f"- {lit(item)}" for item in gone]
            lines.append(f"- {label}: {', '.join(moves)}")
    old = {s["fingerprint"]: s for s in previous.get("shaders", [])}
    new = {s["fingerprint"]: s for s in report.get("shaders", [])}
    for print_ in sorted(set(new) - set(old)):
        lines.append(f"- Shader added or changed: {lit(new[print_]['label'])}")
    for print_ in sorted(set(old) - set(new)):
        lines.append(f"- Shader gone: {lit(old[print_]['label'])}")
    return "\n".join(lines) or "Nothing it asks for, sends or carries changed."


def write_review(config, plan):
    careful, notes, sections = [], [], []

    for change in plan.changes:
        entry = change.entry
        name = f"`{entry.id}`"

        if change.moved_from:
            careful.append(f"{name}: its source moves from `{change.moved_from}` to `{entry.source}`")
        if change.allow_set:
            state = "set" if entry.data.get("allow_unconfined") else "cleared"
            careful.append(f"{name}: allow_unconfined is {state} in this change; only a maintainer sets it")
        careful.extend(f"{name}: {lit(warning)}" for warning in change.warnings)
        # Notes are written with a stranger's words already in code spans.
        notes.extend(f"{name}: {note}" for note in change.notes)

        # Oldest first, so each new version is held against the one before it.
        previous = change.previous
        parts = []
        for added in reversed(change.new):
            report = added.report
            if previous is None and report["format"] == "roxp" and not report.get("sandboxed"):
                careful.append(f"{name}: runs {sandbox_words(report)}")
            careful.extend(f"{name} {lit(added.version)}: {line}" for line in widened(previous, report))

            body = [f"### {lit(added.version)}", facts(config, change, added)]
            if previous is not None:
                body += [f"**Since {lit(previous.get('version', ''))}**", since_section(previous, report)]
            if report.get("description"):
                body += ["**The package's description**", fenced(report["description"])]
            if report["format"] == "roxp":
                card = "**The consent card**" + (" for someone updating" if report.get("update") else "")
                body += [card, fenced(report["card_text"])]
            parts.insert(0, "\n\n".join(body))
            previous = report

        what = "new" if change.first else "update" if change.new else "change"
        head = f"## {name}: {lit(entry.data['name'])}, a {entry.kind} ({what})"
        sections.append("\n\n".join([head] + (parts or ["No new version."])))

    out = ["# Catalogue review", "This is generated by the catalogue's build from the files themselves."]
    if plan.problems:
        out += ["## The build refuses this change", "\n".join(f"- {lit(problem)}" for problem in plan.problems)]
    if careful:
        out += ["## Needs a careful look", "\n".join(f"- {line}" for line in careful)]
    if notes:
        out += ["## Notes", "\n".join(f"- {line}" for line in notes)]
    if not plan.changes and not plan.problems:
        out.append("Nothing to publish.")

    # Whole sections only, so a cut never lands inside a fence.
    blocks = out + sections
    text, kept = "", 0
    for block in blocks:
        if len(text) + len(block) + 2 > LIMIT:
            break
        text += block + "\n\n"
        kept += 1
    if kept < len(blocks):
        text += "The review is cut here; the check's artifact holds all of it.\n\n"

    return text.rstrip("\n") + "\n"


def write_held(plan):
    """What a publish left out and why, for the merged pull request."""
    lines = ["# Not published", "These versions are on the main branch and weren't published:"]
    lines += [f"- `{package_id}` `{tag}` `{asset}`: {lit(why)}" for package_id, tag, asset, why in plan.held]
    lines.append("Each stays unlisted until a pull request that touches its entry is reviewed and merged.")
    return "\n\n".join(lines) + "\n"
