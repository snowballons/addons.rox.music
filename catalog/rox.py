"""rox's own checks, run through `rox --check`, which reads a package the
way rox's import does and prints what it found. The build doesn't second
guess the package format: what rox would refuse, the catalogue refuses,
with rox's reason. The guard below is the one exception, and it reads
only the archive's file list and its manifest.
"""

import json
import os
import subprocess
import zipfile

from .entries import Refused

TIMEOUT = 300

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
    """Refuses a .roxp that ships, in its bin/, a program named like one
    rox runs to find the interpreter its entry declares.

    A rox before 00ce73fe on rox's v2 branch ran that file while checking
    the package, so the check would run the author's program on the build
    machine. That commit stopped rox probing a candidate inside the package.
    Kept while the rox this build pins may be older than that.
    """
    if not str(path).endswith(".roxp"):
        return

    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            info = archive.getinfo("plugin.json") if "plugin.json" in names else None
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


def check(rox, path, scratch, since=None, previews=None):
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
        run = subprocess.run(command, capture_output=True, text=True, timeout=TIMEOUT, env=env, check=False)
    except subprocess.TimeoutExpired:
        raise Refused(f"rox took longer than {TIMEOUT} seconds to check {path.name}") from None

    if run.returncode not in (0, 1):
        raise RuntimeError(f"rox --check failed to run ({run.returncode}): {run.stderr.strip()}")

    try:
        report = json.loads(run.stdout)
    except ValueError:
        raise RuntimeError(f"rox --check printed something other than its report: {run.stdout[:200]!r}") from None

    return report
