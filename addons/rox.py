import json
import os
import subprocess
import zipfile

from . import kinds
from .entries import Refused

TIMEOUT = 300
PROBE_TIMEOUT = 60

# rox has no flag that lists the formats it reads, so the build checks a .roxr of its own first.
PROBE = {
    "renderer.json": json.dumps({
        "id": "addons-probe", "name": "Probe", "version": "1.0.0", "api": 1,
        "entry": {"script": {"path": "probe.py", "interpreter": "python3"}},
        "meta": {"author": "rox add-ons", "license": "MIT"},
        "capabilities": {"renderer": {"label": "Probe"}},
    }, indent=2).encode(),
    "probe.py": b"pass\n",
}

# What rox runs with --version to find a script's interpreter, looking in the package's bin/ first.
PROBED = {"python3": ["py", "python3", "python"]}

MANIFEST_MAX = 1 << 20


def probed_names(interpreter):
    names = PROBED.get(interpreter, [])
    return {name for base in names for name in (base, base + ".exe")}


def guard(path):
    # Some rox builds run a bin/ program named like the interpreter while checking the package,
    # which would run the author's code on the build machine.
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
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(files, key=lambda name: name.encode()):
            data, mode = files[name] if isinstance(files[name], tuple) else (files[name], 0o100644)

            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = mode << 16
            archive.writestr(info, data)


def predates_roxr(rox, scratch):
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
        "addons.json has to pin a rox release that reads .roxr files; CONTRIBUTING.md says how to move the pin"
    )


def check(rox, path, scratch, since=None, previews=None, timeout=TIMEOUT):
    guard(path)

    command = [str(rox), "--check", str(path)]
    if since is not None:
        command += ["--since", str(since)]
    if previews is not None:
        command += ["--previews", str(previews)]

    scratch.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TMPDIR=str(scratch))
    env.pop("GH_TOKEN", None)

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
