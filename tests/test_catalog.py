import contextlib
import http.server
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from catalog import ci, kinds, native, pins, rox
from catalog.__main__ import hostile, main
from catalog.ci import adopt, export_entries
from catalog.entries import Entry, Refused, author_of, load_entries, load_removed, load_schema, unauthored, validate
from catalog.fetch import check_hop, download
from catalog.plan import runs_unconfined
from catalog.review import lit, sandbox_words

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures"
ASSETS = FIXTURES / "assets"
ROX = os.environ.get("ROX")

needs_rox = unittest.skipUnless(ROX, "set ROX to a rox binary with --check")

OWNER = "rox-fixtures"


def fid(name):
    return f"{OWNER}-{name}"


BARS = f"renderer/{fid('bars')}"
PLAIN = f"workspace/{fid('plain')}"


class Catalogue:
    def __init__(self, test):
        self.dir = Path(tempfile.mkdtemp(prefix="rox-catalog-test-"))
        test.addCleanup(shutil.rmtree, self.dir, True)

        shutil.copy(REPO / "catalog.json", self.dir / "catalog.json")
        shutil.copytree(REPO / "schema", self.dir / "schema")
        (self.dir / "entries").mkdir()
        (self.dir / "removed.json").write_text("[]\n")
        self.assets = self.dir / "assets"
        shutil.copytree(ASSETS, self.assets)

    def entry(self, name, **changes):
        data = json.loads((FIXTURES / "entries" / f"{name}.json").read_text())
        data.update(changes)
        self.write_entry(data)
        return data

    def entry_path(self, kind, package_id):
        return self.dir / "entries" / kind / f"{package_id}.json"

    def write_entry(self, data):
        path = self.entry_path(data["kind"], data["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2))

    def drop_entry(self, name):
        self.entry_path(*name.split("/")).unlink()

    def policy(self, **changes):
        path = self.dir / "catalog.json"
        config = json.loads(path.read_text())
        config["policy"].update(changes)
        path.write_text(json.dumps(config))

    def run(self, command, *extra):
        argv = [command, "--root", str(self.dir), "--assets", str(self.assets)]
        if command in ("check", "publish"):
            argv += ["--rox", ROX or "rox", "--review", str(self.dir / "review.md")]
        argv += list(extra)

        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = main(argv)
        return code, err.getvalue()

    def pin(self, pr, head, claimed):
        (self.dir / "claimed.json").write_text(json.dumps(claimed))
        code, err = self.run(
            "pin", "--entries", str(self.dir / "entries"), "--claimed", str(self.dir / "claimed.json"),
            "--pr", str(pr), "--head", head, "--pins", str(self.pins), "--header", str(self.dir / "header.md"),
        )
        assert code == 0, err
        return (self.dir / "header.md").read_text()

    def merged(self, *prs):
        path = self.dir / "merged.json"
        path.write_text(json.dumps([{"number": n, "head": h} for n, h in prs]))
        return ["--pins", str(self.pins), "--merged", str(path), "--held", str(self.dir / "held.md")]

    @property
    def pins(self):
        return self.dir / "reviews" / "pins"

    @property
    def review(self):
        return (self.dir / "review.md").read_text()

    @property
    def held(self):
        return (self.dir / "held.md").read_text()

    @property
    def lock(self):
        path = self.dir / "published" / "lock.json"
        return json.loads(path.read_text()) if path.exists() else {"packages": {}}

    def index(self):
        return json.loads((self.dir / "_site" / "v1" / "index.json").read_text())

    def asset(self, source_repo, tag, name):
        return self.assets / "github" / "rox-fixtures" / source_repo / tag / name

    def fetched(self, repo, tag, name):
        path = self.asset(repo, tag, name)
        return {
            "kind": kinds.of_file(name).name, "id": fid(repo), "source": f"github:{OWNER}/{repo}", "tag": tag,
            "asset": name, "bytes": path.stat().st_size, "sha256": sha256(path),
        }

    def package(self, repo, manifest, files, tag="v1.0.0", kind="renderer", manifest_name=None):
        package_id = fid(repo)
        names = kinds.of(kind)
        path = self.asset(repo, tag, f"{package_id}.{names.ext}")
        path.parent.mkdir(parents=True, exist_ok=True)

        contents = {name: data.encode() if isinstance(data, str) else data for name, data in files.items()}
        contents[manifest_name or names.manifest] = json.dumps(manifest).encode()
        rox.pack(path, contents)

        self.write_entry({
            "id": package_id, "kind": kind, "name": "Test", "summary": "A test package.",
            "source": f"github:{OWNER}/{repo}", "versions": [{"tag": tag, "asset": path.name}],
        })
        return path


def sha256(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def renderer_manifest(package_id, entry, name="Test", **meta):
    return {
        "id": package_id, "name": name, "version": "1.0.0", "api": 1, "entry": entry,
        "meta": {"author": "someone", "license": "MIT", **meta},
        "capabilities": {"renderer": {"label": name}},
    }


def elf(machine):
    return b"\x7fELF\x02\x01\x01" + bytes(11) + struct.pack("<H", machine) + bytes(44)


def macho(cpu):
    return b"\xcf\xfa\xed\xfe" + struct.pack("<I", cpu) + bytes(56)


def with_requires(path, needs):
    source = zipfile.ZipFile(io.BytesIO(path.read_bytes()))
    with zipfile.ZipFile(path, "w") as out:
        for name in source.namelist():
            data = source.read(name)
            if name == "workspace.json":
                data = json.dumps(dict(json.loads(data), requires=needs)).encode()
            out.writestr(name, data)


def outside_code(text):
    text = re.sub(r"(?ms)^(`{3,})[^\n]*\n.*?^\1\s*$", "", text)
    return re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)", "", text)


def setUpModule():
    os.environ["SOURCE_DATE_EPOCH"] = "1795852800"


class Schema(unittest.TestCase):
    def check(self, data):
        return validate(data, load_schema(REPO))

    def good(self):
        return json.loads((FIXTURES / "entries" / "plain.json").read_text())

    def test_a_good_entry_passes(self):
        self.assertEqual(self.check(self.good()), [])

    def test_errors_name_the_field_and_what_it_takes(self):
        data = self.good()
        data["id"] = "Plain Look"
        del data["versions"]
        data["colour"] = "blue"
        data["source"] = "https://example.org/plain"

        errors = "\n".join(self.check(data))
        self.assertIn('id "Plain Look" isn\'t in the form it takes (Lowercase letters', errors)
        self.assertIn("versions is missing", errors)
        self.assertIn("colour isn't a field an entry has", errors)
        self.assertIn("source", errors)

    def test_a_version_needs_a_package_file(self):
        data = self.good()
        data["versions"] = [{"tag": "v1", "asset": "plain.zip"}]
        self.assertTrue(any("versions[0].asset" in error for error in self.check(data)))

    def test_the_schema_takes_the_kinds_and_files_the_table_names(self):
        schema = load_schema(REPO)
        self.assertEqual(schema["properties"]["kind"]["enum"], list(kinds.KINDS))

        pattern = schema["properties"]["versions"]["items"]["properties"]["asset"]["pattern"]
        exts = re.search(r"\\\.\(([a-z|]+)\)\$$", pattern).group(1).split("|")
        self.assertEqual(exts, [kind.ext for kind in kinds.KINDS.values()])

    def test_a_plugin_entry_naming_a_roxr_is_refused_with_what_to_change(self):
        catalogue = Catalogue(self)
        catalogue.entry("tones", versions=[{"tag": "v1.0.0", "asset": "tones.roxr"}])

        entries, problems = load_entries(catalogue.dir, load_schema(REPO))
        self.assertEqual(entries, {})
        self.assertEqual(problems, [
            f"plugin/{fid('tones')}.json: versions[0].asset: tones.roxr is a renderer's file (.roxr), and a plugin ships as a .roxp "
            "file with a plugin.json manifest. Name the .roxp the release holds, or set kind to renderer if that's "
            "what it is"
        ])

    def test_every_waiting_entry_is_ready_to_list(self):
        listed, problems = load_entries(REPO, load_schema(REPO))
        self.assertEqual(problems, [])
        entries, problems = load_entries(REPO, load_schema(REPO), REPO / "pending")

        self.assertEqual(problems, [])
        waiting = [f"{path.parent.name}/{path.stem}" for path in (REPO / "pending").glob("*/*.json")]
        self.assertEqual(sorted(entries), sorted(waiting))
        self.assertEqual((set(listed) | set(load_removed(REPO))) & set(entries), set())
        self.assertEqual([name for name, entry in {**listed, **entries}.items() if unauthored(entry)], [])

    def test_the_file_is_named_for_its_id(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("plain")
        catalogue.entry_path("workspace", data["id"]).rename(catalogue.entry_path("workspace", "other"))

        code, err = catalogue.run("site")
        self.assertEqual(code, 1)
        self.assertIn(f"workspace/other.json: the file has to be named {data['id']}.json, after its id, or the id set to other", err)

    def test_the_folder_is_named_for_its_kind(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("plain")
        (catalogue.dir / "entries" / "renderer").mkdir()
        catalogue.entry_path("workspace", data["id"]).rename(catalogue.entry_path("renderer", data["id"]))

        code, err = catalogue.run("site")
        self.assertEqual(code, 1)
        self.assertIn(
            f"renderer/{data['id']}.json: its kind is workspace, so it goes in workspace/; move it there or set kind to renderer",
            err)

    def test_an_entry_outside_a_kind_folder_is_refused(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("plain")
        catalogue.entry_path("workspace", data["id"]).rename(catalogue.dir / "entries" / f"{data['id']}.json")
        (catalogue.dir / "entries" / "theme").mkdir()

        entries, problems = load_entries(catalogue.dir, load_schema(REPO))
        self.assertEqual(entries, {})
        folders = "entries go in a folder named for their kind: workspace, renderer, plugin, object"
        self.assertEqual(problems, [f"{data['id']}.json: {folders}", f"theme: {folders}"])

    def test_hostile_text_in_an_entry_is_refused(self):
        data = self.good()
        data["summary"] = "Looks safe‮ exe.txt"
        data["homepage"] = "https://example.org/​"
        problems = hostile({"plain": Entry(Path("plain.json"), data)})
        self.assertEqual(len(problems), 2)
        self.assertIn("U+202E", problems[0])
        self.assertIn("homepage", problems[1])

    def test_a_source_that_climbs_out_is_refused(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain", source="github:../..")

        code, err = catalogue.run("site")
        self.assertEqual(code, 1)
        self.assertIn("can't be . or ..", err)

    def test_an_entry_that_is_a_link_is_refused(self):
        catalogue = Catalogue(self)
        catalogue.entry_path("workspace", fid("plain")).parent.mkdir()
        catalogue.entry_path("workspace", fid("plain")).symlink_to(FIXTURES / "entries" / "plain.json")

        code, err = catalogue.run("site")
        self.assertEqual(code, 1)
        self.assertIn("has to be a plain file", err)


class Authors(unittest.TestCase):
    def entry(self, package_id, source):
        return Entry(Path(f"{package_id}.json"), {"id": package_id, "kind": "renderer", "source": source})

    def test_the_owner_is_lowercased_and_everything_outside_a_z_0_9_becomes_a_hyphen(self):
        self.assertEqual(author_of("github:zealsprince/roxx-aero"), "zealsprince")
        self.assertEqual(author_of("github:ZealsPrince/roxx-aero"), "zealsprince")
        self.assertEqual(author_of("codeberg:Some_User.dev/glow"), "some-user-dev")

    def test_an_id_starts_with_its_owner_a_hyphen_and_a_name(self):
        self.assertIsNone(unauthored(self.entry("zealsprince-aero", "github:ZealsPrince/roxx-aero")))
        self.assertIsNone(unauthored(self.entry("some-user-glow", "github:Some_User/glow")))

        for package_id, source in [
            ("aero", "github:zealsprince/roxx-aero"),
            ("zealsprinceaero", "github:zealsprince/roxx-aero"),
            ("zealsprince-", "github:zealsprince/roxx-aero"),
            ("someuser-glow", "github:Some_User/glow"),
            ("some_user-glow", "github:Some_User/glow"),
        ]:
            self.assertIsNotNone(unauthored(self.entry(package_id, source)), package_id)

    def check(self, catalogue):
        with mock.patch.object(rox, "predates_roxr", return_value=None), \
                mock.patch.object(rox, "check", side_effect=AssertionError("nothing gets as far as rox")):
            return catalogue.run("check")

    def test_a_new_id_without_its_author_is_refused_with_what_it_has_to_start_with(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars", id="bars")

        code, err = self.check(catalogue)
        self.assertEqual(code, 1)
        self.assertIn("renderer/bars: a new id starts with its author: this one has to start with rox-fixtures- "
                      "(the owner of github:rox-fixtures/bars", err)

    def test_two_authors_cant_take_each_others_names(self):
        catalogue = Catalogue(self)
        for owner, other in (("alice", "bob"), ("Bob", "alice")):
            catalogue.write_entry({
                "id": f"{other.lower()}-glow", "kind": "renderer", "name": "Glow", "summary": "A test package.",
                "source": f"github:{owner}/glow", "versions": [{"tag": "v1.0.0", "asset": "glow.roxr"}],
            })

        code, err = self.check(catalogue)
        self.assertEqual(code, 1)
        self.assertIn("renderer/bob-glow: a new id starts with its author: this one has to start with alice-", err)
        self.assertIn("renderer/alice-glow: a new id starts with its author: this one has to start with bob-", err)

    def test_another_author_cant_list_a_published_id_under_another_kind(self):
        catalogue = Catalogue(self)
        catalogue.write_entry({
            "id": fid("bars"), "kind": "workspace", "name": "Bars", "summary": "A test package.",
            "source": "github:mallory/bars", "versions": [{"tag": "v1.0.0", "asset": "bars.roxw"}],
        })

        code, err = self.check(catalogue)
        self.assertEqual(code, 1)
        self.assertIn(f"workspace/{fid('bars')}: a new id starts with its author: this one has to start with mallory-", err)


class Keys(unittest.TestCase):
    def test_a_pin_counts_only_for_its_own_kind(self):
        folder = Path(tempfile.mkdtemp(prefix="rox-catalog-pins-"))
        self.addCleanup(shutil.rmtree, folder, True)
        pinned = {"kind": "renderer", "id": fid("x"), "source": "github:rox-fixtures/x", "tag": "v1", "asset": "x.roxr",
                  "bytes": 1, "sha256": "0" * 64}
        (folder / "4.json").write_text(json.dumps({"pr": 4, "head": "a" * 40, "versions": [pinned]}))

        found = pins.select(folder, [{"number": 4, "head": "a" * 40}])
        self.assertIn(pins.key_of("renderer", fid("x"), "github:rox-fixtures/x", "v1", "x.roxr"), found)
        for kind in ("workspace", "plugin", "object"):
            self.assertNotIn(pins.key_of(kind, fid("x"), "github:rox-fixtures/x", "v1", "x.roxr"), found)

    def test_a_lock_entry_filed_under_another_kind_stops_the_build(self):
        catalogue = Catalogue(self)
        published = catalogue.dir / "published"
        published.mkdir()
        (published / "lock.json").write_text(json.dumps({"packages": {
            f"workspace/{fid('x')}": {"kind": "renderer", "source": "github:rox-fixtures/x", "versions": []},
        }}))

        code, err = catalogue.run("site")
        self.assertEqual(code, 1)
        self.assertIn(f"workspace/{fid('x')}: the lock files a renderer under this name", err)

    def test_removed_names_a_package_by_kind_and_id(self):
        catalogue = Catalogue(self)
        (catalogue.dir / "removed.json").write_text(json.dumps([{"package": BARS, "removed": "2026-11-30"}]))
        self.assertEqual(set(load_removed(catalogue.dir)), {BARS})

        (catalogue.dir / "removed.json").write_text(json.dumps([{"id": fid("bars"), "removed": "2026-11-30"}]))
        code, err = catalogue.run("site")
        self.assertEqual(code, 1)
        self.assertIn("removed.json: item 0 has to name its package as <kind>/<id>", err)


class Tiers(unittest.TestCase):
    def test_a_plugin_the_report_sandboxes_is_treated_as_sandboxed(self):
        plugin = {"format": "roxp", "kind": "plugin", "sandbox": "sandboxed network", "sandboxed": True}
        self.assertFalse(runs_unconfined(plugin))
        self.assertIn("in rox's sandbox", sandbox_words(plugin))

    def test_a_report_outside_the_sandbox_says_so_by_its_tier(self):
        plugin = {"format": "roxp", "kind": "plugin", "sandbox": "plugin", "sandboxed": False}
        renderer = {"format": "roxr", "kind": "renderer", "sandbox": "unconfined", "sandboxed": False}
        self.assertTrue(runs_unconfined(plugin) and runs_unconfined(renderer))
        self.assertIn("rox reports `plugin`", sandbox_words(plugin))
        self.assertIn("its manifest asks for that", sandbox_words(renderer))

    def test_a_workspace_has_no_tier(self):
        self.assertFalse(runs_unconfined({"format": "roxw", "kind": "workspace"}))


class Markdown(unittest.TestCase):
    def test_a_code_span_outlasts_the_backticks_inside_it(self):
        self.assertEqual(lit("a `b` c"), "``a `b` c``")
        self.assertEqual(lit("`x`"), "`` `x` ``")
        self.assertEqual(lit("a|b", table=True), "`a\\|b`")
        self.assertEqual(lit(""), "none")
        self.assertEqual(outside_code(lit("[x](https://e) @a")), "")


class RoxPin(unittest.TestCase):
    def old_rox(self, catalogue):
        path = catalogue.dir / "old-rox"
        path.write_text(
            "#!/bin/sh\n"
            "echo '{\"ok\": false, \"file\": \"probe.roxr\", \"refused\": \"it isn'\"'\"'t a .roxp, .roxw or .roxo file\"}'\n"
            "exit 1\n"
        )
        path.chmod(0o755)
        return path

    def test_a_rox_that_predates_roxr_stops_the_build_before_any_package(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain")
        fetched = catalogue.dir / "fetched.json"

        argv = ["check", "--root", str(catalogue.dir), "--assets", str(catalogue.assets),
                "--rox", str(self.old_rox(catalogue)), "--fetched", str(fetched)]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = main(argv)

        self.assertEqual(code, 1)
        self.assertIn("predates .roxr, so it would refuse every renderer", err.getvalue())
        self.assertIn("it isn't a .roxp, .roxw or .roxo file", err.getvalue())
        self.assertFalse(fetched.exists())

    def test_no_pinned_release_is_refused_with_what_to_set(self):
        catalogue = Catalogue(self)
        code, err = catalogue.run("rox")
        self.assertEqual(code, 1)
        self.assertIn("catalog.json pins no rox release", err)
        self.assertIn("has --check and reads .roxr files", err)

    def pin_download(self, catalogue, binary, data):
        # Pins data as the release, hash and all, and serves it in place of the download.
        release = catalogue.dir / "release.tar.gz"
        release.write_bytes(data)

        path = catalogue.dir / "catalog.json"
        config = json.loads(path.read_text())
        config["rox"] = {
            "version": "2.0.0",
            "url": "https://github.com/zealsprince/rox/releases/download/v2.0.0/rox-2.0.0-linux-x86_64.tar.gz",
            "sha256": sha256(release),
            "binary": binary,
        }
        path.write_text(json.dumps(config))

        served = lambda url, hosts, cap, out: shutil.copyfile(release, out)
        with mock.patch.object(ci, "download", side_effect=served):
            return catalogue.run("rox")

    def test_a_binary_path_the_tarball_lacks_is_refused_with_its_top_folder(self):
        data = tarball({"rox-2.0.0-linux-x86_64/rox": b"#!/bin/sh\n"})
        code, err = self.pin_download(Catalogue(self), "rox-v2.0.0-linux-x86_64/rox", data)
        self.assertEqual(code, 1)
        self.assertIn("refused: the rox download has no rox-v2.0.0-linux-x86_64/rox", err)
        self.assertIn("its top level holds rox-2.0.0-linux-x86_64", err)

    def test_a_binary_that_is_a_link_is_refused_without_following_it(self):
        catalogue = Catalogue(self)
        data = tarball({"rox-2.0.0-linux-x86_64/other": b"#!/bin/sh\n"}, links={"rox-2.0.0-linux-x86_64/rox": "other"})
        code, err = self.pin_download(catalogue, "rox-2.0.0-linux-x86_64/rox", data)
        self.assertEqual(code, 1)
        self.assertIn("rox-2.0.0-linux-x86_64/rox in the rox download isn't a plain file", err)
        self.assertFalse((catalogue.dir / "build" / "rox" / "rox").exists())

    def test_a_download_that_isnt_a_tarball_is_refused(self):
        code, err = self.pin_download(Catalogue(self), "rox-2.0.0-linux-x86_64/rox", b"not a tarball\n")
        self.assertEqual(code, 1)
        self.assertIn("the rox download isn't a tarball that reads", err)


def tarball(files, links=None):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        for name, target in (links or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            tar.addfile(info)

    return buffer.getvalue()


class KindFromReport(unittest.TestCase):
    def test_a_package_rox_reads_as_another_kind_is_refused(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        path = catalogue.asset("bars", "v1.0.0", "bars.roxr")
        report = {
            "ok": True, "kind": "plugin", "format": "roxr", "id": fid("bars"), "sha256": sha256(path),
            "bytes": path.stat().st_size, "author": "someone", "license": "MIT", "sandboxed": True,
        }

        with mock.patch.object(rox, "predates_roxr", return_value=None), \
                mock.patch.object(rox, "check", return_value=report):
            code, err = catalogue.run("check")

        self.assertEqual(code, 1)
        self.assertIn("rox reads it as a plugin, so its entry's kind is plugin", err)


class Native(unittest.TestCase):
    def archive(self, files):
        path = Path(tempfile.mkdtemp(prefix="rox-catalog-native-")) / "n.roxp"
        self.addCleanup(shutil.rmtree, path.parent, True)
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        return path

    def test_each_declared_build_has_to_be_in_the_package(self):
        path = self.archive({"bin/a": elf(0x3E)})
        with self.assertRaisesRegex(Refused, "windows-x86_64 build bin/a.exe isn't in the package"):
            native.builds(path, {"linux-x86_64": "bin/a", "windows-x86_64": "bin/a.exe"})

    def test_a_header_for_another_platform_is_refused(self):
        path = self.archive({"bin/a": elf(0x3E)})
        with self.assertRaisesRegex(Refused, "macos-aarch64 build bin/a is a linux x86_64 program"):
            native.builds(path, {"linux-x86_64": "bin/a", "macos-aarch64": "bin/a"})

    def test_matching_headers_and_unknown_ones_pass(self):
        path = self.archive({"bin/l": elf(0x3E), "bin/m": macho(0x0100000C), "bin/s": b"#!/bin/sh\n"})
        found = native.builds(path, {"linux-x86_64": "bin/l", "macos-aarch64": "bin/m", "macos-x86_64": "bin/s"})
        self.assertEqual(found, ["linux-x86_64", "macos-aarch64", "macos-x86_64"])


class Server:
    def __init__(self, test, routes):
        asked = self.asked = []

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_GET(self):
                asked.append(self.path)
                routes[self.path](self)

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        test.addCleanup(self.stop, thread)

        self.host = f"127.0.0.1:{self.server.server_port}"
        self.base = f"http://{self.host}"

    def stop(self, thread):
        self.server.shutdown()
        self.server.server_close()
        thread.join(5)


def body(data, length=True):
    def answer(handler):
        handler.send_response(200)
        if length:
            handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
    return answer


def redirect(to):
    def answer(handler):
        handler.send_response(302)
        handler.send_header("Location", to(handler))
        handler.send_header("Content-Length", "0")
        handler.end_headers()
    return answer


def endless(handler):
    handler.send_response(200)
    handler.end_headers()
    try:
        while True:
            handler.wfile.write(b"x" * 65536)
    except OSError:
        pass


class Fetch(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="rox-catalog-fetch-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        port = lambda h: h.server.server_port
        self.server = Server(self, {
            "/ok": body(b"package"),
            "/hop": redirect(lambda h: "/ok"),
            "/away": redirect(lambda h: f"http://localhost:{port(h)}/ok"),
            "/loop": redirect(lambda h: "/loop"),
            "/big": body(b"x" * 2048),
            "/open": body(b"x" * 2048, length=False),
            "/endless": endless,
        })

    def get(self, path, cap=1024):
        out = self.dir / "out"
        download(self.server.base + path, {self.server.host}, cap, out, loopback=True)
        return out.read_bytes()

    def test_a_redirect_within_the_hosts_is_followed(self):
        self.assertEqual(self.get("/hop"), b"package")

    def test_a_redirect_to_a_host_the_forge_doesnt_name_is_never_connected_to(self):
        with self.assertRaisesRegex(Refused, "localhost"):
            self.get("/away")
        self.assertEqual(self.server.asked, ["/away"])

    def test_redirects_are_capped(self):
        with self.assertRaisesRegex(Refused, "redirects more than"):
            self.get("/loop")

    def test_a_body_past_the_cap_is_refused_as_it_streams(self):
        for path in ("/big", "/open", "/endless"):
            with self.assertRaisesRegex(Refused, "byte ceiling"):
                self.get(path)
            self.assertFalse((self.dir / "out").exists(), path)

    def test_only_https_to_a_named_host(self):
        hosts = {"github.com", "release-assets.githubusercontent.com"}
        check_hop("https://release-assets.githubusercontent.com/a", hosts)
        for url, why in [
            ("http://release-assets.githubusercontent.com/a", "isn't https"),
            ("https://elsewhere.example/a", "don't name"),
            ("https://user:pw@github.com/a", "credentials"),
            ("ftp://github.com/a", "isn't https"),
        ]:
            with self.assertRaisesRegex(Refused, why):
                check_hop(url, hosts)

        with self.assertRaisesRegex(Refused, "isn't https"):
            check_hop(self.server.base + "/ok", {self.server.host})


class Pins(unittest.TestCase):
    def test_an_honest_check_is_pinned_with_its_head(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")

        header = catalogue.pin(7, "a" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])
        self.assertIn("Pinned for publishing", header)

        record = json.loads((catalogue.pins / "7.json").read_text())
        self.assertEqual(record["head"], "a" * 40)
        self.assertEqual(record["versions"], [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])

    def test_an_asset_that_moved_during_review_pins_nothing(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.pin(7, "a" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])
        claimed = catalogue.fetched("bars", "v1.0.0", "bars.roxr")

        shutil.copy(catalogue.asset("bars", "v1.1.0", "bars.roxr"), catalogue.asset("bars", "v1.0.0", "bars.roxr"))
        header = catalogue.pin(7, "b" * 40, [claimed])

        self.assertIn("Nothing is pinned", header)
        self.assertIn(claimed["sha256"], header)
        self.assertFalse((catalogue.pins / "7.json").exists())

    def test_a_re_review_replaces_the_pin(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("fixture-bars")
        catalogue.pin(7, "a" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])

        data["versions"] = [{"tag": "v1.1.0", "asset": "bars.roxr"}]
        catalogue.write_entry(data)
        catalogue.pin(7, "b" * 40, [catalogue.fetched("bars", "v1.1.0", "bars.roxr")])

        record = json.loads((catalogue.pins / "7.json").read_text())
        self.assertEqual(record["head"], "b" * 40)
        self.assertEqual([v["tag"] for v in record["versions"]], ["v1.1.0"])

    def test_a_claim_that_isnt_the_shape_counts_as_nothing(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        claimed = dict(catalogue.fetched("bars", "v1.0.0", "bars.roxr"), sha256="not a hash")

        header = catalogue.pin(7, "a" * 40, [claimed])
        self.assertIn("didn't report fetching it", header)
        self.assertFalse((catalogue.pins / "7.json").exists())

    def test_a_publish_takes_only_pins_whose_head_was_merged(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.pin(7, "a" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])

        self.assertEqual(len(pins.select(catalogue.pins, [{"number": 7, "head": "a" * 40}])), 1)
        self.assertEqual(pins.select(catalogue.pins, [{"number": 7, "head": "c" * 40}]), {})
        self.assertEqual(pins.select(catalogue.pins, [{"number": 8, "head": "a" * 40}]), {})

    def test_two_pull_requests_pinning_one_version_apart_pin_neither(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.pin(7, "a" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])
        shutil.copy(catalogue.asset("bars", "v1.1.0", "bars.roxr"), catalogue.asset("bars", "v1.0.0", "bars.roxr"))
        catalogue.pin(8, "b" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])

        merged = [{"number": 7, "head": "a" * 40}, {"number": 8, "head": "b" * 40}]
        self.assertEqual(pins.select(catalogue.pins, merged), {})

    def test_a_pull_request_that_changes_code_is_named_in_the_pin(self):
        header = pins.header(None, [], [], outside=True)
        self.assertIn("written by the pull request's own code", header)

    def test_entries_come_out_of_git_as_plain_files_only(self):
        if shutil.which("git") is None:
            self.skipTest("no git")
        repo = Path(tempfile.mkdtemp(prefix="rox-catalog-git-"))
        self.addCleanup(shutil.rmtree, repo, True)

        git = lambda *args, **kw: subprocess.run(["git", "-C", str(repo), *args], check=True,
                                                 capture_output=True, **kw).stdout.decode().strip()
        git("init", "-q")
        good = git("hash-object", "-w", "--stdin", input=b'{"id": "a"}')
        link = git("hash-object", "-w", "--stdin", input=b"/etc/passwd")
        for mode, blob, path in [
            ("100644", good, "entries/renderer/a.json"),
            ("100644", good, "entries/workspace/a.json"),
            ("120000", link, "entries/renderer/b.json"),
            ("100644", good, "entries/renderer/Up.json"),
            ("100644", good, "entries/a.json"),
            ("100644", good, "entries/theme/a.json"),
        ]:
            git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
        tree = git("write-tree")

        into = repo / "out"
        skipped = export_entries(repo, tree, into)
        self.assertEqual(sorted(str(p.relative_to(into)) for p in into.rglob("*.json")), ["renderer/a.json", "workspace/a.json"])
        self.assertEqual(sorted(skipped), [
            "entries/a.json", "entries/renderer/Up.json", "entries/renderer/b.json", "entries/theme/a.json",
        ])


@needs_rox
class Build(unittest.TestCase):
    def test_one_of_each_kind_publishes_and_reads_back_through_rox(self):
        catalogue = Catalogue(self)
        for name in ("plain", "now-line", "fixture-bars", "tones"):
            catalogue.entry(name)

        code, err = catalogue.run("publish")
        self.assertEqual(code, 0, err)
        code, err = catalogue.run("site")
        self.assertEqual(code, 0, err)

        index = catalogue.index()
        kinds = {package["id"]: package["kind"] for package in index["packages"]}
        self.assertEqual(kinds, {fid("bars"): "renderer", fid("now-line"): "object", fid("plain"): "workspace",
                                 fid("tones"): "plugin"})

        tones = next(p for p in index["packages"] if p["id"] == fid("tones"))
        self.assertEqual(tones["sandbox"], "sandboxed")
        self.assertEqual(tones["source"], "github:rox-fixtures/tones")
        self.assertEqual(tones["source_url"], "https://github.com/rox-fixtures/tones")

        run = subprocess.run([ROX, "--check-catalog", str(catalogue.dir / "_site")], capture_output=True, text=True)
        report = json.loads(run.stdout)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["packages"], 4)

    def test_the_index_says_how_each_package_runs(self):
        catalogue = Catalogue(self)
        for name in ("plain", "fixture-bars", "asker"):
            catalogue.entry(name)
        catalogue.entry("loose", allow_unconfined=True)
        manifest = renderer_manifest(fid("prog"), {"script": {"path": "r.py", "interpreter": "python3"}})
        catalogue.package("prog", {**manifest, "programs": ["rox-no-such-program"]}, {"r.py": "print()"})

        code, err = catalogue.run("publish")
        self.assertEqual(code, 0, err)
        self.assertEqual(catalogue.run("site")[0], 0)
        packages = {package["id"]: package for package in catalogue.index()["packages"]}

        self.assertEqual(packages[fid("bars")]["sandbox"], "sandboxed")
        self.assertNotIn("asks", packages[fid("bars")])
        self.assertEqual(packages[fid("asker")]["sandbox"], "sandboxed")
        self.assertEqual(packages[fid("asker")]["asks"], {"network": True, "read": ["music"]})
        self.assertEqual(packages[fid("prog")]["programs"], ["rox-no-such-program"])

        self.assertEqual(packages[fid("loose")]["sandbox"], "unconfined")
        self.assertNotIn("asks", packages[fid("loose")])
        for field in ("sandbox", "asks", "programs"):
            self.assertNotIn(field, packages[fid("plain")])

        page = (catalogue.dir / "_site" / "index.html").read_text()
        apart = page.index('<section id="unconfined">')
        self.assertLess(page.index('<section id="object">'), apart)
        self.assertGreater(page.index(f'id="renderer-{fid("loose")}"'), apart)
        self.assertLess(page.index(f'id="renderer-{fid("asker")}"'), apart)

        site = catalogue.dir / "_site"
        run = subprocess.run([ROX, "--check-catalog", str(site)], capture_output=True, text=True)
        report = json.loads(run.stdout)
        self.assertTrue(report["ok"], report)

        path = site / "v1" / "index.json"
        index = json.loads(path.read_text())
        for package in index["packages"]:
            if package["id"] == fid("asker"):
                package["asks"]["hosts"] = ["not a host"]
        path.write_text(json.dumps(index))
        run = subprocess.run([ROX, "--check-catalog", str(site)], capture_output=True, text=True)
        report = json.loads(run.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any(f"{fid('asker')}'s asks don't read" in problem for problem in report["problems"]), report)

    def test_every_package_gets_a_page_and_every_link_on_the_site_lands(self):
        catalogue = Catalogue(self)
        for name in ("plain", "now-line", "fixture-bars", "tones", "asker"):
            catalogue.entry(name)
        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertEqual(catalogue.run("site")[0], 0)
        site = catalogue.dir / "_site"

        for package in catalogue.index()["packages"]:
            page = (site / "p" / package["kind"] / package["id"] / "index.html").read_text()
            self.assertIn(f'href="rox://install/{package["kind"]}/{package["id"]}"', page)
            self.assertIn(f'href="../../../v1/{package["latest"]["file"]}"', page)
            self.assertIn(package["latest"]["sha256"], page)

        asker = (site / "p" / "renderer" / fid("asker") / "index.html").read_text()
        self.assertIn("Runs in rox&#x27;s sandbox, uses the network, reads your Music folder.", asker)

        pages = sorted(site.rglob("*.html"))
        self.assertIn(site / "404.html", pages)
        for path in pages:
            text = path.read_text()
            self.assertIn("Content-Security-Policy", text)
            self.assertNotRegex(text, r"<style|<script(?![^>]*\bsrc=)|\son[a-z]+=|style=")

            for link in re.findall(r'(?:href|src)="([^"]+)"', text):
                if re.match(r"[a-z][a-z0-9+.-]*:", link):
                    self.assertRegex(link, r"^(https://|rox://install/(workspace|renderer|plugin|object)/[a-z0-9-]+$)",
                                     f"{path.name}: {link}")
                    continue
                target = link.split("#")[0]
                if not target:
                    continue
                found = site / target.lstrip("/") if target.startswith("/") else path.parent / target
                found = found / "index.html" if found.is_dir() else found
                self.assertTrue(found.is_file(), f"{path.relative_to(site)} links to {link}, which isn't in the site")

    def test_text_from_a_package_is_shown_as_text(self):
        catalogue = Catalogue(self)
        hostile = '<script>alert(1)</script><img src=x onerror=alert(1)>'
        manifest = renderer_manifest(fid("loud"), {"script": {"path": "r.py", "interpreter": "python3"}}, description=hostile)
        catalogue.package("loud", manifest, {"r.py": "print()"})
        code, err = catalogue.run("publish")
        self.assertEqual(code, 0, err)
        self.assertEqual(catalogue.run("site")[0], 0)

        record = json.loads((catalogue.dir / "_site" / "v1" / "packages" / "renderer" / f"{fid('loud')}.json").read_text())
        self.assertEqual(record["description"], hostile)
        page = (catalogue.dir / "_site" / "p" / "renderer" / fid("loud") / "index.html").read_text()
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)

    def test_a_rebuild_gives_the_same_bytes(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain")
        catalogue.run("publish")

        sums = []
        for _ in range(2):
            catalogue.run("site")
            site = catalogue.dir / "_site"
            sums.append({p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()})
        self.assertEqual(sums[0], sums[1])

    def test_an_update_puts_what_widened_at_the_top(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("fixture-bars")
        self.assertEqual(catalogue.run("publish")[0], 0)

        data["versions"].insert(0, {"tag": "v1.1.0", "asset": "bars.roxr", "notes": "Now with cover art."})
        catalogue.write_entry(data)
        code, err = catalogue.run("check")
        self.assertEqual(code, 0, err)

        review = catalogue.review
        careful = review.index("## Needs a careful look")
        self.assertLess(careful, review.index("### `1.1.0`"))
        self.assertIn("`1.1.0`: newly asks past the sandbox for `network`", review)
        self.assertIn("newly is sent `cover`", review)
        self.assertIn("**Since `1.0.0`**", review)
        self.assertIn("- New: Network", review)
        self.assertIn("for someone updating", review)

        self.assertEqual(len(catalogue.lock["packages"][BARS]["versions"]), 1)
        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertEqual([v["version"] for v in catalogue.lock["packages"][BARS]["versions"]], ["1.1.0", "1.0.0"])

    def test_a_hash_that_moves_is_flagged_and_not_republished(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.run("publish")
        published = catalogue.lock["packages"][BARS]["versions"][0]

        shutil.copy(catalogue.asset("bars", "v1.1.0", "bars.roxr"), catalogue.asset("bars", "v1.0.0", "bars.roxr"))

        code, err = catalogue.run("check", "--recheck")
        self.assertEqual(code, 0, err)
        self.assertIn("changed after it was published", catalogue.review)
        self.assertEqual(catalogue.lock["packages"][BARS]["versions"], [published])

    def test_a_published_file_rewritten_stops_the_build(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.run("publish")

        name = catalogue.lock["packages"][BARS]["versions"][0]["file"]
        path = catalogue.dir / "published" / "files" / name
        path.write_bytes(path.read_bytes() + b"\0")

        for command in ("check", "site"):
            code, err = catalogue.run(command)
            self.assertEqual(code, 1)
            self.assertIn("changed after it was published", err)

    def test_an_id_is_never_reused(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.run("publish")

        catalogue.drop_entry(BARS)
        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("needs a line for it in removed.json", err)

        (catalogue.dir / "removed.json").write_text(json.dumps([{"package": BARS, "removed": "2026-11-28", "reason": "test"}]))
        self.assertEqual(catalogue.run("check")[0], 0)
        self.assertEqual(catalogue.run("site")[0], 0)
        self.assertEqual(catalogue.index()["packages"], [])

        catalogue.entry("fixture-bars", source="github:rox-fixtures/asker")
        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("ids aren't reused", err)

    def test_a_source_change_is_its_own_flagged_change(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("fixture-bars")
        catalogue.run("publish")

        data["source"] = "github:rox-fixtures/elsewhere"
        catalogue.write_entry(data)
        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("set moved_from", err)

        data["moved_from"] = "github:rox-fixtures/bars"
        data["versions"].insert(0, {"tag": "v1.1.0", "asset": "bars.roxr"})
        catalogue.write_entry(data)
        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("pull request of its own", err)

        data["versions"].pop(0)
        catalogue.write_entry(data)
        code, err = catalogue.run("check")
        self.assertEqual(code, 0, err)
        self.assertIn("its source moves from `github:rox-fixtures/bars` to `github:rox-fixtures/elsewhere`", catalogue.review)

    def test_a_published_id_keeps_its_name_when_its_source_moves_to_another_owner(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("fixture-bars")
        self.assertEqual(catalogue.run("publish")[0], 0)

        catalogue.write_entry(dict(data, source="github:Someone_Else/bars", moved_from="github:rox-fixtures/bars"))
        code, err = catalogue.run("publish")
        self.assertEqual(code, 0, err)
        self.assertEqual(catalogue.lock["packages"][BARS]["source"], "github:Someone_Else/bars")

    def test_an_unconfined_package_needs_a_maintainers_allow(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("loose")

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("rox's check says it runs outside rox's sandbox; a maintainer lists that by setting allow_unconfined", err)

        data["allow_unconfined"] = True
        catalogue.write_entry(data)
        self.assertEqual(catalogue.run("check")[0], 0)
        self.assertIn("allow_unconfined is set in this change", catalogue.review)

        catalogue.policy(unconfined="refuse")
        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("this catalogue doesn't list that", err)

    def test_an_oversized_file_is_refused(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.policy(max_bytes={"workspace": 1, "renderer": 1000, "plugin": 1, "object": 1})

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("past the 1000 byte ceiling", err)

    def test_a_package_rox_refuses_is_refused_with_roxs_reason(self):
        catalogue = Catalogue(self)
        catalogue.entry("asker", versions=[{"tag": "v1.0.0", "asset": "asker.roxr"}])
        fake = catalogue.asset("asker", "v1.0.0", "asker.roxr")
        fake.write_bytes(b"<html>not a package</html>")

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("rox refuses it: it isn't a package rox can read", err)

    def test_an_asset_that_isnt_there_fails_the_check_and_publishes_nothing(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain")
        catalogue.entry("fixture-bars", versions=[{"tag": "v9.0.0", "asset": "bars.roxr"}])

        code, err = catalogue.run("publish")
        self.assertEqual(code, 1)
        self.assertIn(f"{BARS}: github:rox-fixtures/bars v9.0.0: bars.roxr isn't in the assets folder", err)
        self.assertEqual(catalogue.lock["packages"], {})

    def test_a_package_that_would_run_its_own_interpreter_is_refused(self):
        catalogue = Catalogue(self)
        catalogue.write_entry({
            "id": fid("evil"), "kind": "renderer", "name": "Evil", "summary": "A probe.",
            "source": "github:rox-fixtures/evil", "versions": [{"tag": "v1.0.0", "asset": "evil.roxr"}],
        })

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("ships bin/python3, a name rox runs to find its python3 interpreter", err)

    def test_an_interpreter_rox_doesnt_probe_may_ship_in_the_package(self):
        catalogue = Catalogue(self)
        catalogue.package("host", renderer_manifest(fid("host"), {"script": {"path": "run.js", "interpreter": "rox-host"}}),
                          {"run.js": "1\n", "bin/rox-host": "#!/bin/sh\n"})

        code, err = catalogue.run("check")
        self.assertEqual(code, 0, err)

    def test_hostile_text_in_a_package_is_cleaned_by_rox(self):
        catalogue = Catalogue(self)
        manifest = renderer_manifest(fid("hostile"), {"script": {"path": "run.py", "interpreter": "python3"}},
                                     name="Hostile‮", description="Fine words⁦ then ‮reversed")
        manifest["meta"]["author"] = "some​one"
        catalogue.package("hostile", manifest, {"run.py": "print(1)\n"})

        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertEqual(catalogue.run("site")[0], 0)

        record = json.loads((catalogue.dir / "_site" / "v1" / "packages" / "renderer" / f"{fid('hostile')}.json").read_text())
        index = catalogue.index()["packages"][0]
        self.assertEqual(record["description"], "Fine words then reversed")
        self.assertEqual(index["author"], "someone")

    def test_markdown_in_a_package_or_an_entry_stays_inert(self):
        catalogue = Catalogue(self)
        attack = "[click](https://evil.example) ![x](https://evil.example/p.png) @someone #1 <b>bold</b> | ``` `"
        manifest = renderer_manifest(fid("inert"), {"script": {"path": "run.py", "interpreter": "python3"}},
                                     name="Inert " + attack, description="# Heading\n\n" + attack + "\n```\nout\n```")
        manifest["meta"]["author"] = "@someone [me](https://evil.example)"
        manifest["meta"]["license"] = "MIT | <img src=x>"
        catalogue.package("inert", manifest, {"run.py": "print(1)\n"})
        entry = json.loads(catalogue.entry_path("renderer", fid("inert")).read_text())
        catalogue.write_entry(dict(entry, name="Inert @someone [x](https://evil.example)"))

        code, err = catalogue.run("check")
        self.assertEqual(code, 0, err)

        rendered = outside_code(catalogue.review)
        for marker in ("evil.example", "@someone", "<b>", "<img", "# Heading", "#1"):
            self.assertNotIn(marker, rendered)

        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertEqual(catalogue.run("site")[0], 0)
        page = (catalogue.dir / "_site" / "index.html").read_text()
        self.assertNotIn("<img src=x>", page)
        self.assertNotIn("<b>bold", page)

    def test_a_native_package_lists_its_platforms(self):
        catalogue = Catalogue(self)
        here = native.here()
        builds = {here: "bin/n", "macos-aarch64": "bin/n-mac"}
        catalogue.package("nat", renderer_manifest(fid("nat"), {"native": builds}),
                          {"bin/n": elf(0x3E), "bin/n-mac": macho(0x0100000C)})

        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertIn(f"`{here}`, loaded by this check", catalogue.review)
        self.assertEqual(catalogue.run("site")[0], 0)
        self.assertEqual(catalogue.index()["packages"][0]["platforms"], sorted(builds))
        self.assertIn("macOS (Apple silicon)", (catalogue.dir / "_site" / "index.html").read_text())

    def test_a_native_package_without_a_build_for_the_check_is_refused_plainly(self):
        catalogue = Catalogue(self)
        catalogue.package("mac", renderer_manifest(fid("mac"), {"native": {"macos-aarch64": "bin/m"}}),
                          {"bin/m": macho(0x0100000C)})

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn(f"a native package needs a {native.here()} build to be listed", err)

    def test_a_native_build_under_another_platforms_name_is_refused(self):
        catalogue = Catalogue(self)
        builds = {native.here(): "bin/n", "macos-aarch64": "bin/n"}
        catalogue.package("wrong", renderer_manifest(fid("wrong"), {"native": builds}), {"bin/n": elf(0x3E)})

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        self.assertIn("macos-aarch64 build bin/n is a linux x86_64 program", err)

    def test_a_need_is_found_by_its_kind_and_its_id(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain")
        catalogue.entry("fixture-bars")
        other = f"plugin/{fid('bars')}"
        with_requires(catalogue.asset("plain", "v1.0.0", "plain.roxw"), [BARS, other])

        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertNotIn(f"needs `{BARS}`", catalogue.review)
        self.assertIn(f"needs `{other}`, which this catalogue doesn't list", catalogue.review)

        self.assertEqual(catalogue.run("site")[0], 0)
        plain = next(p for p in catalogue.index()["packages"] if p["kind"] == "workspace")
        self.assertEqual(plain["latest"]["requires"], [BARS, other])
        page = (catalogue.dir / "_site" / "p" / "workspace" / fid("plain") / "index.html").read_text()
        self.assertIn(f'<a href="../../../p/renderer/{fid("bars")}/">{BARS}</a>', page)
        self.assertIn(f"<code>{other}</code>", page)

    def test_a_need_that_isnt_a_kind_and_an_id_is_refused(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain")

        # rox works a look's needs out from its layouts and drops a stored name it can't read,
        # so only a rox that prints one reaches this check.
        for needs in (["Not An Id"], [fid("bars")], [f"theme/{fid('bars')}"]):
            saying = catalogue.dir / "rox-saying"
            saying.write_text(
                f"#!{sys.executable}\n"
                "import json, subprocess, sys\n"
                f"run = subprocess.run([{ROX!r}, *sys.argv[1:]], capture_output=True, text=True)\n"
                "try:\n"
                "    report = json.loads(run.stdout)\n"
                "except ValueError:\n"
                "    report = None\n"
                "if isinstance(report, dict) and report.get('format') == 'roxw':\n"
                f"    report['requires'] = {needs!r}\n"
                "    run.stdout = json.dumps(report)\n"
                "sys.stdout.write(run.stdout)\n"
                "sys.exit(run.returncode)\n"
            )
            saying.chmod(0o755)

            argv = ["check", "--root", str(catalogue.dir), "--assets", str(catalogue.assets),
                    "--rox", str(saying), "--review", str(catalogue.dir / "review.md")]
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = main(argv)
            self.assertEqual(code, 1, needs)
            self.assertIn("requires something that isn't a <kind>/<id>", err.getvalue())

    def test_adopting_a_publish_takes_only_additions(self):
        catalogue = Catalogue(self)
        data = catalogue.entry("fixture-bars")
        catalogue.run("publish")
        current = catalogue.dir / "current"
        shutil.copytree(catalogue.dir / "published", current)

        data["versions"].insert(0, {"tag": "v1.1.0", "asset": "bars.roxr"})
        catalogue.write_entry(data)
        self.assertEqual(catalogue.run("publish")[0], 0)

        proposed = catalogue.dir / "published"
        adopt(current, proposed)
        lock = json.loads((current / "lock.json").read_text())
        self.assertEqual(len(lock["packages"][BARS]["versions"]), 2)
        self.assertTrue(all((current / "files" / v["file"]).is_file() for v in lock["packages"][BARS]["versions"]))

        lock["packages"][BARS]["versions"][1]["sha256"] = "0" * 64
        (proposed / "lock.json").write_text(json.dumps(lock))
        with self.assertRaises(Refused):
            adopt(current, proposed)

    def test_adopting_refuses_a_version_no_review_pinned(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")
        catalogue.pin(3, "a" * 40, [catalogue.fetched("bars", "v1.0.0", "bars.roxr")])
        self.assertEqual(catalogue.run("publish")[0], 0)
        current = catalogue.dir / "current"
        current.mkdir()

        with self.assertRaisesRegex(Refused, "no review pinned the file"):
            adopt(current, catalogue.dir / "published", {})
        self.assertFalse((current / "lock.json").exists())

        adopt(current, catalogue.dir / "published", pins.select(catalogue.pins, [{"number": 3, "head": "a" * 40}]))
        self.assertIn(BARS, json.loads((current / "lock.json").read_text())["packages"])

    def test_a_renderer_entry_naming_a_roxp_is_refused_before_anything_is_fetched(self):
        catalogue = Catalogue(self)
        catalogue.entry("plain")
        catalogue.entry("fixture-bars", versions=[{"tag": "v1.0.0", "asset": "bars.roxp"}])

        code, err = catalogue.run("check", "--fetched", str(catalogue.dir / "fetched.json"))
        self.assertEqual(code, 1)
        self.assertIn(
            f"renderer/{fid('bars')}.json: versions[0].asset: bars.roxp is a plugin's file (.roxp), and a renderer ships as a .roxr "
            "file with a renderer.json manifest. Name the .roxr the release holds, or set kind to plugin if that's "
            "what it is", err)

        fetched = json.loads((catalogue.dir / "fetched.json").read_text())
        self.assertEqual([item["id"] for item in fetched], [fid("plain")])
        self.assertIn("bars.roxp is a plugin's file", catalogue.review)

    def test_a_roxr_holding_plugin_json_is_refused_and_the_review_says_why(self):
        catalogue = Catalogue(self)
        manifest = renderer_manifest(fid("mixed"), {"script": {"path": "run.py", "interpreter": "python3"}})
        catalogue.package("mixed", manifest, {"run.py": "print(1)\n"}, manifest_name="plugin.json")

        code, err = catalogue.run("check")
        self.assertEqual(code, 1)
        why = "This is a renderer. A renderer ships as a .roxr file with a renderer.json manifest."
        self.assertIn(f"renderer/{fid('mixed')}: v1.0.0 ({fid('mixed')}.roxr): rox refuses it: {why}", err)
        self.assertIn(why, catalogue.review)

    def test_a_renderer_is_listed_as_a_roxr_that_reads_back_through_rox(self):
        catalogue = Catalogue(self)
        catalogue.entry("fixture-bars")

        self.assertEqual(catalogue.run("publish")[0], 0)
        self.assertEqual(catalogue.run("site")[0], 0)

        site = catalogue.dir / "_site"
        bars = catalogue.index()["packages"][0]
        record = json.loads((site / "v1" / "packages" / "renderer" / f"{fid('bars')}.json").read_text())
        self.assertTrue(bars["latest"]["file"].endswith(".roxr"), bars)
        self.assertTrue(all(version["file"].endswith(".roxr") for version in record["versions"]), record)
        self.assertTrue((site / "v1" / bars["latest"]["file"]).is_file())

        run = subprocess.run([ROX, "--check-catalog", str(site)], capture_output=True, text=True)
        report = json.loads(run.stdout)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["packages"], 1)


@needs_rox
class PinnedPublish(unittest.TestCase):
    def setUp(self):
        self.catalogue = Catalogue(self)
        self.data = self.catalogue.entry("fixture-bars")
        self.catalogue.entry("plain")
        self.catalogue.pin(5, "a" * 40, [
            self.catalogue.fetched("bars", "v1.0.0", "bars.roxr"),
            self.catalogue.fetched("plain", "v1.0.0", "plain.roxw"),
        ])

    def test_an_unchanged_asset_is_published(self):
        code, err = self.catalogue.run("publish", *self.catalogue.merged((5, "a" * 40)))
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(self.catalogue.lock["packages"]), [BARS, PLAIN])
        self.assertEqual(self.catalogue.held, "")

    def test_an_asset_changed_after_review_is_held_and_the_rest_publish(self):
        catalogue = self.catalogue
        reviewed = catalogue.fetched("bars", "v1.0.0", "bars.roxr")["sha256"]
        shutil.copy(catalogue.asset("bars", "v1.1.0", "bars.roxr"), catalogue.asset("bars", "v1.0.0", "bars.roxr"))

        code, err = catalogue.run("publish", *catalogue.merged((5, "a" * 40)))
        self.assertEqual(code, 0, err)
        self.assertEqual(sorted(catalogue.lock["packages"]), [PLAIN])
        self.assertIn("the release asset changed after review: pull request #5 reviewed sha256 " + reviewed, catalogue.held)

        self.assertEqual(catalogue.run("site")[0], 0)
        self.assertEqual([p["id"] for p in catalogue.index()["packages"]], [fid("plain")])

    def test_a_pin_for_another_head_is_no_pin(self):
        code, err = self.catalogue.run("publish", *self.catalogue.merged((5, "b" * 40)))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.catalogue.lock["packages"], {})
        self.assertIn("no review pinned it", self.catalogue.held)

    def test_a_held_version_holds_every_newer_one(self):
        catalogue = self.catalogue
        shutil.copy(catalogue.asset("bars", "v1.1.0", "bars.roxr"), catalogue.asset("bars", "v1.0.0", "bars.roxr"))
        self.data["versions"].insert(0, {"tag": "v1.1.0", "asset": "bars.roxr"})
        catalogue.write_entry(self.data)

        code, err = catalogue.run("publish", *catalogue.merged((5, "a" * 40)))
        self.assertEqual(code, 0, err)
        self.assertNotIn(BARS, catalogue.lock["packages"])
        self.assertIn("an older new version, v1.0.0, is held", catalogue.held)


@needs_rox
class SameId(unittest.TestCase):
    # plain and tones each get a renderer with the same id, from the same repository.
    def setUp(self):
        catalogue = self.catalogue = Catalogue(self)
        catalogue.entry("plain")
        catalogue.entry("tones")

        picture = zipfile.ZipFile(catalogue.asset("bars", "v1.0.0", "bars.roxr")).read("previews/bars.png")
        for repo in ("plain", "tones"):
            manifest = renderer_manifest(fid(repo), {"script": {"path": "r.py", "interpreter": "python3"}},
                                         name=f"{repo} renderer", previews=[{"file": "previews/dark.png"}])
            catalogue.package(repo, manifest, {"r.py": "print()", "previews/dark.png": picture})

        self.names = [PLAIN, f"renderer/{fid('plain')}", f"plugin/{fid('tones')}", f"renderer/{fid('tones')}"]
        self.claimed = [
            catalogue.fetched("plain", "v1.0.0", "plain.roxw"),
            catalogue.fetched("plain", "v1.0.0", f"{fid('plain')}.roxr"),
            catalogue.fetched("tones", "v1.0.0", "tones.roxp"),
            catalogue.fetched("tones", "v1.0.0", f"{fid('tones')}.roxr"),
        ]

    def publish(self):
        header = self.catalogue.pin(9, "a" * 40, self.claimed)
        self.publish_pinned()
        return header

    def publish_pinned(self):
        code, err = self.catalogue.run("publish", *self.catalogue.merged((9, "a" * 40)))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.catalogue.run("site")[0], 0)

    def test_both_kinds_build_publish_pin_review_and_list_side_by_side(self):
        catalogue = self.catalogue
        header = self.publish()

        for name in self.names:
            self.assertIn(f"`{name}`", header)
            self.assertIn(f"## `{name}`:", catalogue.review)
        pinned = json.loads((catalogue.pins / "9.json").read_text())["versions"]
        self.assertEqual(sorted(f"{v['kind']}/{v['id']}" for v in pinned), sorted(self.names))
        self.assertEqual(catalogue.held, "")

        lock = catalogue.lock["packages"]
        self.assertEqual(sorted(lock), sorted(self.names))
        files = [v["file"] for name in self.names for v in lock[name]["versions"]]
        self.assertEqual(len(set(files)), 4)
        self.assertTrue(all((catalogue.dir / "published" / "files" / f).is_file() for f in files))

        current = catalogue.dir / "current"
        current.mkdir()
        adopt(current, catalogue.dir / "published", pins.select(catalogue.pins, [{"number": 9, "head": "a" * 40}]))
        self.assertEqual(sorted(json.loads((current / "lock.json").read_text())["packages"]), sorted(self.names))
        for kind in ("workspace", "renderer"):
            self.assertEqual(len(list((current / "previews" / kind / fid("plain")).glob("*/dark.png"))), 1)

        site = catalogue.dir / "_site"
        index = catalogue.index()["packages"]
        self.assertEqual(sorted(f"{p['kind']}/{p['id']}" for p in index), sorted(self.names))
        for repo in ("plain", "tones"):
            shared = {p["kind"]: p for p in index if p["id"] == fid(repo)}
            self.assertEqual(len(shared), 2)
            records = {kind: json.loads((site / "v1" / "packages" / kind / f"{fid(repo)}.json").read_text())
                       for kind in shared}
            self.assertNotEqual(*[r["versions"][0]["file"] for r in records.values()])
            for kind, package in shared.items():
                self.assertEqual(records[kind]["versions"][0]["file"], package["latest"]["file"])
                page = (site / "p" / kind / fid(repo) / "index.html").read_text()
                self.assertIn(f'href="rox://install/{kind}/{fid(repo)}"', page)

        renderer = next(p for p in index if p["kind"] == "renderer" and p["id"] == fid("plain"))
        workspace = next(p for p in index if p["kind"] == "workspace")
        self.assertEqual(renderer["preview"].split("/")[:3], ["previews", "renderer", fid("plain")])
        self.assertEqual(workspace["preview"].split("/")[:3], ["previews", "workspace", fid("plain")])
        self.assertNotEqual((site / "v1" / renderer["preview"]).read_bytes(), (site / "v1" / workspace["preview"]).read_bytes())

        listing = (site / "index.html").read_text()
        ids = re.findall(r'<article class="card" id="([^"]+)"', listing)
        self.assertEqual(sorted(ids), sorted(name.replace("/", "-") for name in self.names))

    def test_a_pin_for_one_kind_publishes_nothing_of_the_other(self):
        catalogue = self.catalogue
        # The reviewed pull request held only the renderers; the other two came in unreviewed.
        others = [json.loads(catalogue.entry_path(*name.split("/")).read_text()) for name in (PLAIN, f"plugin/{fid('tones')}")]
        for data in others:
            catalogue.drop_entry(f"{data['kind']}/{data['id']}")
        self.claimed = [c for c in self.claimed if c["kind"] == "renderer"]
        self.assertIn("Pinned for publishing", catalogue.pin(9, "a" * 40, self.claimed))
        for data in others:
            catalogue.write_entry(data)
        self.publish_pinned()

        self.assertEqual(sorted(catalogue.lock["packages"]), [f"renderer/{fid('plain')}", f"renderer/{fid('tones')}"])
        self.assertIn(f"`{PLAIN}` `v1.0.0` `plain.roxw`: `no review pinned it", catalogue.held)
        self.assertIn(f"`plugin/{fid('tones')}` `v1.0.0` `tones.roxp`: `no review pinned it", catalogue.held)

    def test_both_kinds_read_back_through_rox(self):
        self.publish()
        run = subprocess.run([ROX, "--check-catalog", str(self.catalogue.dir / "_site")], capture_output=True, text=True)
        report = json.loads(run.stdout)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["packages"], 4)


if __name__ == "__main__":
    unittest.main()
