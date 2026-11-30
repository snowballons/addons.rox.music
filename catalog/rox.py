"""rox's own checks, run through `rox --check`, which reads a package the
way rox's import does and prints what it found. The build doesn't second
guess the package format: what rox would refuse, the catalogue refuses,
with rox's reason. The guard below is the one exception, and it reads
only the archive's file list and its manifest.

Before it checks anything, the build checks a renderer of its own, so a
rox that predates .roxr files stops the build with that reason instead of
refusing every renderer with its own.
"""

import json
import os
import subprocess
import zipfile

from . import kinds
from .entries import Refused

TIMEOUT = 300
PROBE_TIMEOUT = 60

# A renderer every rox that reads .roxr files passes. rox has no flag that
# says which formats it reads, so the build checks this first.
PROBE = {
    "renderer.json": json.dumps({
        "id": "catalogue-probe", "name": "Probe", "version": "1.0.0", "api": 1,
        "entry": {"script": {"path": "probe.py", "interpreter": "python3"}},
        "meta": {"author": "rox catalogue", "license": "MIT"},
        "capabilities": {"renderer": {"label": "Probe"}},
    }, indent=2).encode(),
    "probe.py": b"pass\n",
}

# The programs rox runs with --version to find the interpreter a script
# entry names, searching the package's own bin/ first. Only python3 is
# probed this way; every other interpreter is taken as found unrun.
PROBED = {"python3": ["py", "python3", "python"]}

# Where a manifest stops being a manifest and starts being a zip bomb.
MANIFEST_MAX = 1 << 20


def probed_names(interpreter):
    names = PROBED.get(interpreter, [])
    return {name for base in names for name in (base, base + ".exe")}


def guard(path):
    """Refuses a renderer or a plugin that ships, in its bin/, a program
    named like one rox runs to find the interpreter its entry declares.

    A rox before ee104d9d on rox's v2 branch ran that file while checking
    the package, so the check would run the author's program on the build
    machine. That commit stopped rox probing a candidate inside the package.
    Kept while the rox this build pins may be older than that.
    """
    kind = kinds.of_file(path)
    if kind is None or not kind.runs:
        return

    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            info = archive.getinfo(kind.manifest) if kind.manifest in names else None
            if info is None or info.file_size > MANIFEST_MAX:
                return
            manifest = json.loads(archive.read(info))
    except (zipfile.BadZipFile, ValueError, KeyError, OSError):
        return

    if not isinstance(manifest, dict):
        return
    entry = manifest.get("entry")
    script = entry.get("script") if isinstance(entry, dict) else None
    interpreter = script.get("interpreter") if isinstance(script, dict) else None
    if not isinstance(interpreter, str):
        return

    shipped = {name[4:] for name in names if name.startswith("bin/") and "/" not in name[4:]}
    clash = sorted(shipped & probed_names(interpreter))
    if clash:
        raise Refused(
            f"the package ships bin/{clash[0]}, a name rox runs to find its {interpreter} interpreter, "
            "and some rox builds run it while checking the package; leave the interpreter out of the package"
        )


def pack(path, files):
    """An archive the way rox's Pack writes one (`rox_package::pack`):
    entries in byte order of name, deflated, stamped 1980-01-01, the Unix
    mode in the external attributes and no folder entries. `files` maps a
    name to its bytes, or to (bytes, mode) for a mode other than a plain
    file's 0o100644."""
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(files, key=lambda name: name.encode()):
            data, mode = files[name] if isinstance(files[name], tuple) else (files[name], 0o100644)

            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = mode << 16
            archive.writestr(info, data)


def predates_roxr(rox, scratch):
    """Why `rox` can't check a .roxr, or None when it passes the probe."""
    scratch.mkdir(parents=True, exist_ok=True)
    path = scratch / "probe.roxr"
    pack(path, PROBE)

    try:
        report = check(rox, path, scratch / "tmp", timeout=PROBE_TIMEOUT)
    except (Refused, RuntimeError, OSError) as e:
        return str(e)

    if report.get("ok") and report.get("format") == "roxr" and report.get("kind") == "renderer":
        return None
    return report.get("refused") or f"it reports the probe as format {report.get('format')!r}, kind {report.get('kind')!r}"


def predates(label, why):
    return (
        f"{label} predates .roxr, so it would refuse every renderer. Checking a known-good .roxr it said: {why}. "
        "catalog.json has to pin a rox release that reads .roxr files; CONTRIBUTING.md says how to move the pin"
    )


def check(rox, path, scratch, since=None, previews=None, timeout=TIMEOUT):
    """rox's report on `path` as a dict. A refusal comes back as a report
    with `ok` false and rox's reason."""
    guard(path)

    command = [str(rox), "--check", str(path)]
    if since is not None:
        command += ["--since", str(since)]
    if previews is not None:
        command += ["--previews", str(previews)]

    scratch.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TMPDIR=str(scratch))

    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired:
        raise Refused(f"rox took longer than {timeout} seconds to check {path.name}") from None

    if run.returncode not in (0, 1):
        raise RuntimeError(f"rox --check failed to run ({run.returncode}): {run.stderr.strip()}")

    try:
        report = json.loads(run.stdout)
    except ValueError:
        raise RuntimeError(f"rox --check printed something other than its report: {run.stdout[:200]!r}") from None

    return report
