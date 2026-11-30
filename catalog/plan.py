"""What a build would change: the entries held against what's published,
every new version fetched and put through rox's checks and the policy.

Nothing here writes to the published folder. `publish` takes the plan and
does that; a pull request's check stops at the plan and its review.

With `pins`, what the review recorded for each version (see pins.py), a
version is published only when the file fetched now is the one reviewed.
One that isn't is held: left out of this publish and named, with every
newer version of the same entry, so the published order never has a gap.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import kinds, native, rox
from .entries import Refused
from .fetch import fetch
from .pins import key_of
from .review import lit
from .store import file_name, sha256_of

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


@dataclass
class NewVersion:
    tag: str
    asset: str
    path: Path
    report: dict
    version: str = ""
    file: str = ""
    min_rox: str = ""
    previews: Path | None = None
    platforms: list | None = None


@dataclass
class Change:
    entry: object
    first: bool
    new: list = field(default_factory=list)
    previous: dict | None = None
    moved_from: str | None = None
    allow_set: bool = False
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)


@dataclass
class Plan:
    changes: list
    problems: list
    removed: list = field(default_factory=list)
    # Every version fetched, as pins.py records it, whether or not it passed.
    fetched: list = field(default_factory=list)
    # (entry id, tag, asset, why) for each version a publish left out.
    held: list = field(default_factory=list)


def version_of(report, tag):
    """The package's own version, or the tag without a leading v when the
    package carries none."""
    found = (report.get("version") or "").strip()
    if found:
        return found
    return re.sub(r"^v(?=\d)", "", tag)


def make_plan(config, entries, removed, store, rox_path, scratch, assets=None, recheck=False, pins=None):
    problems = list(store.verify())
    changes, fetched, held = [], [], []
    policy = config.policy

    for package_id in entries:
        if package_id in removed:
            problems.append(f"{package_id}: the id was used by a package that was removed, and ids aren't reused")

    gone = [package_id for package_id in store.packages if package_id not in entries]
    for package_id in gone:
        if package_id not in removed:
            problems.append(
                f"{package_id}: taking an entry out needs a line for it in removed.json, so its id is never reused"
            )

    for package_id, entry in sorted(entries.items()):
        if package_id in removed:
            continue

        context = Context(config, store, rox_path, scratch / package_id, assets, pins, problems, fetched, held)
        try:
            change = plan_entry(context, entry, recheck)
        except Refused as e:
            problems.append(f"{package_id}: {e}")
            continue
        if change is None:
            continue

        changes.append(change)

    # rox names a missing need from the index and offers it only when it's
    # listed, so a need nobody lists leaves the look short of a piece.
    for change in changes:
        for added in change.new:
            for need in added.report.get("requires", []):
                if need not in entries:
                    change.notes.append(
                        f"{lit(added.version)} needs {lit(need)}, which this catalogue doesn't list, so rox can't offer it"
                    )

    problems.extend(site_budget(policy, entries, store, changes))
    return Plan(changes, problems, removed=[i for i in gone if i in removed], fetched=fetched, held=held)


@dataclass
class Context:
    config: object
    store: object
    rox: Path
    scratch: Path
    assets: Path | None
    pins: dict | None
    problems: list
    fetched: list
    held: list


def plan_entry(context, entry, recheck):
    store = context.store
    locked = store.packages.get(entry.id)
    published = {version["tag"]: version for version in locked["versions"]} if locked else {}
    change = Change(entry=entry, first=locked is None)
    say = lambda text: context.problems.append(f"{entry.id}: {text}")

    if locked and locked["kind"] != entry.kind:
        say(f"it was published as a {locked['kind']}, and a kind doesn't change")
        return None

    # A source is the repository every version comes from. Moving it is its
    # own change, made on purpose and shown to the reviewer first.
    moved = locked is not None and locked["source"] != entry.source
    given = entry.data.get("moved_from")
    if moved and given != locked["source"]:
        say(f"its source was {locked['source']}; to move it, set moved_from to that in the same change")
    elif not moved and given is not None:
        say("moved_from is only for a change of source; take it out")
    elif moved:
        change.moved_from = locked["source"]

    if bool(entry.data.get("allow_unconfined")) != bool(locked and locked.get("allow_unconfined")):
        change.allow_set = True

    # Published versions stay listed, in their order, under the new ones.
    tags = [version["tag"] for version in entry.versions]
    if len(set(tags)) != len(tags):
        say("a tag is listed twice")
        return None

    kept = [tag for tag in tags if tag in published]
    if locked and kept != [version["tag"] for version in locked["versions"]]:
        say("every published version stays in versions, in the order it was published, under any new one")
    first_kept = tags.index(kept[0]) if kept else len(tags)
    if any(tag not in published for tag in tags[first_kept:]):
        say("a new version goes at the top of versions, above every published one")

    for version in entry.versions:
        locked_version = published.get(version["tag"])
        if locked_version and locked_version["asset"] != version["asset"]:
            say(f"{version['tag']} was published from {locked_version['asset']}, and a published version doesn't change")

    new = [version for version in entry.versions if version["tag"] not in published]
    if new and change.moved_from:
        say("a change of source is a pull request of its own, with no new version in it")
        return None

    newest = locked["versions"][0] if locked else None
    change.previous = store.report(newest["file"]) if newest else None
    previous_file = store.path(newest["file"]) if newest else None

    taken = {version["version"] for version in locked["versions"]} if locked else set()
    holding = None
    for version in reversed(new):
        if holding:
            context.held.append((entry.id, version["tag"], version["asset"], f"an older new version, {holding}, is held"))
            continue

        added = check_version(context, entry, version, previous_file, say)
        if isinstance(added, str):
            holding = version["tag"]
            context.held.append((entry.id, version["tag"], version["asset"], added))
            continue
        if added is None:
            continue
        if added.version in taken:
            say(f"{added.version} is already listed; a new release needs a new version")
            continue

        taken.add(added.version)
        change.new.insert(0, added)

        bare_tag = re.sub(r"^v(?=\d)", "", added.tag)
        if added.version != bare_tag:
            change.notes.append(
                f"the package calls itself version {lit(added.version)}, and that's what rox and the listing "
                f"show; its release tag {lit(added.tag)} appears only here"
            )

    # A published release whose asset moved since: the catalogue keeps
    # serving the copy it reviewed, and the reviewer hears about it.
    if recheck and locked:
        for version in locked["versions"]:
            try:
                again = fetch(context.config.forges, locked["source"], version["tag"], version["asset"], entry.kind,
                              context.config.policy["max_bytes"][entry.kind],
                              context.scratch / "recheck" / version["tag"], context.assets)
            except Refused as e:
                change.warnings.append(f"{version['tag']}: {e}")
                continue
            if sha256_of(again) != version["sha256"]:
                change.warnings.append(
                    f"{version['tag']}: the release asset {version['asset']} changed after it was published; "
                    "the catalogue keeps serving the copy it published"
                )

    if not change.first and not change.new and not change.moved_from and not change.allow_set and not change.warnings:
        return None
    return change


def check_version(context, entry, version, previous_file, say):
    """The version, checked, as a NewVersion. None when it's refused, which
    `say` has recorded, and a reason as text when a publish holds it."""
    config = context.config
    tag, asset = version["tag"], version["asset"]
    policy = config.policy
    label = f"{tag} ({asset})"
    scratch = context.scratch

    kind = kinds.of(entry.kind)
    path = fetch(config.forges, entry.source, tag, asset, entry.kind, policy["max_bytes"][entry.kind], scratch / tag,
                 context.assets)
    digest = sha256_of(path)
    context.fetched.append({
        "id": entry.id, "source": entry.source, "tag": tag, "asset": asset,
        "bytes": path.stat().st_size, "sha256": digest,
    })

    # The file has to be the one the review pinned, before rox reads it.
    if context.pins is not None:
        pin = context.pins.get(key_of(entry.id, entry.source, tag, asset))
        if pin is None:
            return "no review pinned it; it's published after a pull request's review pins it"
        if pin["sha256"] != digest:
            return (
                f"the release asset changed after review: pull request #{pin['pr']} reviewed sha256 "
                f"{pin['sha256']}, and the asset now has {digest}; it's listed after a new review"
            )

    previews = scratch / tag / "previews"
    since = previous_file if kind.runs else None
    report = rox.check(context.rox, path, scratch / tag / "tmp", since=since, previews=previews)

    if not report.get("ok"):
        why = report.get("refused") or ""
        if why.startswith("no build for "):
            why += (
                f"; rox loads only the native build for the platform it runs on, and this catalogue's "
                f"check runs on {native.here()}, so a native package needs a {native.here()} build to be listed"
            )
        say(f"{label}: rox refuses it: {why}")
        return None

    failed = False
    def refuse(text):
        nonlocal failed
        say(f"{label}: {text}")
        failed = True

    if report["kind"] != entry.kind:
        refuse(f"rox reads it as a {report['kind']}, so its entry's kind is {report['kind']}")
    if report.get("format") != kind.ext:
        refuse(f"rox reads it as a .{report.get('format')} file, and a {entry.kind} ships as a .{kind.ext}")
    if kind.runs and report["id"] != entry.id:
        refuse(f"its {kind.manifest} says id {report['id']}, and the entry is {entry.id}")
    if report["sha256"] != digest:
        refuse("rox read other bytes than the build holds")

    if policy.get("require_author") and not report.get("author"):
        refuse("the package names no author; set it in the package's own card")
    if policy.get("require_license") and not report.get("license"):
        refuse("the package names no licence; set it in the package's own card")
    if policy.get("skipped_previews") == "refuse" and report.get("previews_skipped"):
        refuse("rox would skip a preview: " + "; ".join(report["previews_skipped"]))
    if len(report.get("previews", [])) > policy.get("max_previews", 6):
        refuse(f"it carries more than {policy['max_previews']} previews")

    # rox drops an index entry whose requires holds anything but a plain id,
    # so the package would vanish from the Catalog without a word.
    for need in report.get("requires", []):
        if not isinstance(need, str) or not SLUG.match(need):
            refuse("it requires something that isn't a plain id, and rox would drop it from the Catalog")
            break

    if runs_unconfined(report):
        if policy.get("unconfined") == "refuse":
            refuse("rox's check says it runs outside rox's sandbox, and this catalogue doesn't list that")
        elif not entry.data.get("allow_unconfined"):
            refuse("rox's check says it runs outside rox's sandbox; a maintainer lists that by setting allow_unconfined")

    platforms = None
    builds = (report.get("entry") or {}).get("native")
    if isinstance(builds, dict):
        try:
            platforms = native.builds(path, builds)
        except Refused as e:
            refuse(str(e))

    if failed:
        return None

    found = NewVersion(tag=tag, asset=asset, path=path, report=report, previews=previews, platforms=platforms)
    found.version = version_of(report, tag)
    found.file = file_name(entry.id, found.version, report["sha256"], entry.kind)
    found.min_rox = version.get("min_rox") or policy["min_rox"]
    return found


def runs_unconfined(report):
    """Whatever rox's report says a package's tier is. A workspace or an
    object runs nothing of its own, so it has none."""
    return kinds.runs(report) and not report.get("sandboxed")


def site_budget(policy, entries, store, changes):
    total = 0
    for package_id, package in store.packages.items():
        if package_id in entries:
            total += sum(version["bytes"] for version in package["versions"])
    for change in changes:
        total += sum(added.report["bytes"] for added in change.new)

    ceiling = policy.get("max_site_bytes")
    if ceiling and total > ceiling:
        return [f"the published files come to {total} bytes, past the site's {ceiling}"]
    return []
