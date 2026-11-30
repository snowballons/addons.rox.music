"""The catalogue's build.

    python3 -m catalog check   --rox <rox> [--assets <dir>] [--published <dir>] [--review <file>] [--fetched <file>]
    python3 -m catalog publish --rox <rox> [--assets <dir>] [--published <dir>] [--pins <dir> --merged <file> --held <file>]
    python3 -m catalog site    [--published <dir>] [--out <dir>] [--repository <url>]
    python3 -m catalog rox     --out <dir>
    python3 -m catalog adopt   --published <dir> --proposed <dir> [--pins <dir> --merged <file>]
    python3 -m catalog pin     --entries <dir> --published <dir> --claimed <file> --pr <n> --head <sha>
                               --pins <dir> --header <file> [--changed <file>] [--assets <dir>]
    python3 -m catalog export  --rev <commit> --entries <dir>

`check` reads every entry, fetches each version not yet published, runs
rox's checks and the policy on it, and writes the review and the list of
what it fetched. It writes nothing to the published folder. `publish` does
the same and then adds the new files to the published folder; given pins,
it publishes only the files the reviews pinned and writes what it held.
`site` writes the site from the entries and the published folder. `rox`
downloads the rox build catalog.json pins and prints its path. `adopt`
takes only the additions from a proposed published folder into the real
one. `pin` fetches the new versions of a pull request's entries without
running anything and records their hashes when the check saw the same.
`export` writes a commit's entries out of git as plain files. Each exits 1
when something is refused, with every reason on stderr.
"""

import argparse
import datetime
import json
import os
import shutil
import sys
import unicodedata
from pathlib import Path

from . import ci, pins as pinning, rox
from .entries import Refused, load_config, load_entries, load_removed, load_schema
from .plan import make_plan
from .review import write_held, write_review
from .site import build_site
from .store import Store

ROOT = Path(__file__).resolve().parent.parent


def hostile(entries):
    """Entry text that could hide or reorder words around it: control,
    format, line and paragraph separator characters, which include every
    bidirectional override and zero-width character."""
    problems = []
    for entry in entries.values():
        texts = [(name, entry.data.get(name, "")) for name in ("name", "summary", "homepage", "moved_from")]
        texts += [(f"versions[{n}].notes", v.get("notes", "")) for n, v in enumerate(entry.versions)]
        for field, text in texts:
            allowed_breaks = field.endswith("notes")
            for char in text:
                if allowed_breaks and char == "\n":
                    continue
                if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp"):
                    problems.append(f"{entry.id}: {field} holds the character U+{ord(char):04X}, which can hide or reorder text")
                    break
    return problems


def now():
    """UTC to the second. SOURCE_DATE_EPOCH pins it, for tests and rebuilds."""
    pinned = os.environ.get("SOURCE_DATE_EPOCH")
    moment = (
        datetime.datetime.fromtimestamp(int(pinned), datetime.timezone.utc)
        if pinned
        else datetime.datetime.now(datetime.timezone.utc)
    )
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def publish(plan, store, stamp):
    for change in plan.changes:
        entry = change.entry
        if change.moved_from:
            store.set_source(entry.id, entry.source)

        for added in reversed(change.new):
            record = {
                "version": added.version,
                "tag": added.tag,
                "asset": added.asset,
                "file": added.file,
                "bytes": added.report["bytes"],
                "sha256": added.report["sha256"],
                "min_rox": added.min_rox,
                "published": stamp,
            }
            store.add(entry.id, entry.kind, entry.source, record, added.path, added.report, added.previews)

        if entry.id in store.packages:
            store.packages[entry.id]["allow_unconfined"] = bool(entry.data.get("allow_unconfined"))

    store.save()


def given_pins(args):
    """The pins a publish or an adopt holds new versions to, or None when
    neither flag is given, as on a maintainer's own machine."""
    if args.pins is None and args.merged is None:
        return None
    if args.pins is None or args.merged is None:
        raise Refused("--pins and --merged go together")
    return pinning.select(args.pins, ci.read_merged(args.merged))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m catalog")
    parser.add_argument("command", choices=["check", "publish", "site", "rox", "adopt", "pin", "export"])
    parser.add_argument("--root", default=ROOT, type=Path, help="the catalogue's repository")
    parser.add_argument("--published", type=Path, help="the published folder (default: <root>/published)")
    parser.add_argument("--rox", type=Path, help="a rox binary with --check")
    parser.add_argument("--assets", type=Path, help="read release assets from this folder, offline")
    parser.add_argument("--review", type=Path, help="write the review to this file")
    parser.add_argument("--fetched", type=Path, help="check: write what was fetched, as JSON, to this file")
    parser.add_argument("--out", type=Path, help="the site folder (default: <root>/_site)")
    parser.add_argument("--recheck", action="store_true", help="fetch published versions again to see if an asset moved")
    parser.add_argument("--proposed", type=Path, help="adopt: the published folder a check job wrote")
    parser.add_argument("--pins", type=Path, help="the pins folder of the reviews branch")
    parser.add_argument("--merged", type=Path, help="the merged pull requests, as [{number, head}]")
    parser.add_argument("--held", type=Path, help="publish: write what was held back to this file")
    parser.add_argument("--entries", type=Path, help="pin, export: a folder of entries")
    parser.add_argument("--claimed", type=Path, help="pin: the check's list of what it fetched")
    parser.add_argument("--pr", type=int, help="pin: the pull request's number")
    parser.add_argument("--head", help="pin: the commit the check ran on")
    parser.add_argument("--header", type=Path, help="pin: write the words above the review here")
    parser.add_argument("--changed", type=Path, help="pin: the pull request's changed paths, one a line")
    parser.add_argument("--rev", help="export: the commit to read entries from")
    parser.add_argument("--repository", help="site: the repository the build runs in, which catalog.json has to name")
    args = parser.parse_args(argv)

    root = args.root
    published = args.published or root / "published"

    if args.command == "export":
        skipped = ci.export_entries(root, args.rev, args.entries)
        for path in skipped:
            print(f"skipped {path!r}: not an entry file", file=sys.stderr)
        return 0

    store = Store(published)
    try:
        config = load_config(root)
        entries, problems = load_entries(root, load_schema(root), args.entries if args.command == "pin" else None)
        removed = load_removed(root)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    problems += hostile(entries)

    try:
        if args.command == "rox":
            print(ci.get_rox(config, args.out or root / "build" / "rox"))
            return 0
        if args.command == "adopt":
            ci.adopt(published, args.proposed, given_pins(args))
            return 0
        if args.command == "pin":
            return pin(args, config, entries, removed, store, problems)
    except Refused as e:
        return fail([str(e)])

    if args.command == "site":
        problems += store.verify()
        if args.repository and args.repository.rstrip("/") != config.repository.rstrip("/"):
            problems.append(f"catalog.json names the repository {config.repository}, and this build runs in {args.repository}")
        if problems:
            return fail(problems)
        index = build_site(config, entries, store, args.out or root / "_site")
        print(f"{len(index)} packages")
        return 0

    if args.rox is None:
        print("check and publish need --rox, a rox binary that has --check", file=sys.stderr)
        return 2

    try:
        pins = given_pins(args) if args.command == "publish" else None
    except Refused as e:
        return fail([str(e)])

    scratch = root / "build" / "scratch"
    if scratch.exists():
        shutil.rmtree(scratch)

    why = rox.predates_roxr(args.rox, scratch / "probe")
    if why:
        return fail([rox.predates(f"the rox at {args.rox}", why)])

    plan = make_plan(config, entries, removed, store, args.rox, scratch, args.assets, args.recheck, pins)
    plan.problems[:0] = problems

    if args.review:
        args.review.parent.mkdir(parents=True, exist_ok=True)
        args.review.write_text(write_review(config, plan), encoding="utf-8")
    if args.fetched:
        args.fetched.parent.mkdir(parents=True, exist_ok=True)
        args.fetched.write_text(json.dumps(plan.fetched, indent=2) + "\n", encoding="utf-8")
    if args.held:
        args.held.parent.mkdir(parents=True, exist_ok=True)
        args.held.write_text(write_held(plan) if plan.held else "", encoding="utf-8")

    if plan.problems:
        return fail(plan.problems)

    if args.command == "publish":
        publish(plan, store, now())

    added = sum(len(change.new) for change in plan.changes)
    verb = "published" if args.command == "publish" else "to publish"
    print(f"{added} new versions {verb}, {len(plan.changes)} entries changed, {len(plan.held)} held")
    return 0


def pin(args, config, entries, removed, store, problems):
    """The review workflow's own fetch of a pull request's new versions,
    recorded as its pin when the check fetched the same files."""
    for needed in ("entries", "claimed", "pr", "head", "pins", "header"):
        if getattr(args, needed) is None:
            raise Refused(f"pin needs --{needed}")

    scratch = args.root / "build" / "pin"
    if scratch.exists():
        shutil.rmtree(scratch)

    fetched, unfetched = pinning.fetch_new(config, entries, removed, store, scratch, args.assets)
    mismatches = problems + pinning.compare(fetched, pinning.read_claimed(args.claimed))
    written = pinning.record(args.pins, args.pr, args.head, fetched, mismatches)

    outside = False
    if args.changed and args.changed.is_file():
        paths = args.changed.read_text(encoding="utf-8").split("\n")
        # pending/ is entries waiting on a release, which the build never reads.
        outside = any(p and not (p.startswith(("entries/", "pending/")) or p == "removed.json") for p in paths)

    args.header.parent.mkdir(parents=True, exist_ok=True)
    args.header.write_text(pinning.header(written, mismatches, unfetched, outside), encoding="utf-8")
    return 0


def fail(problems):
    for problem in problems:
        print(f"refused: {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
