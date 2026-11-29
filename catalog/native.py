"""What the build can say about a native package's builds without running
them. `rox --check` loads only the build for the platform it runs on, so
for every other platform this is all there is: the file the manifest names
is in the archive, and if its header is a program format the build knows,
that format and processor match the platform it's declared for.

A header this doesn't recognise, a launcher script for one, passes: the
build can't say it's wrong.
"""

import platform
import struct
import zipfile

from .entries import Refused

# Rust's std::env::consts names, which rox's platform keys are made of.
OS_NAMES = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}
ARCH_NAMES = {"x86_64": "x86_64", "AMD64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64", "ARM64": "aarch64"}

ELF_MACHINES = {0x3E: "x86_64", 0xB7: "aarch64"}
MACHO_CPUS = {0x01000007: "x86_64", 0x0100000C: "aarch64"}
PE_MACHINES = {0x8664: "x86_64", 0xAA64: "aarch64"}

HEADER = 4096


def here():
    """The platform key rox would look a native build up under on this
    machine, the one `rox --check` loads."""
    system, machine = platform.system(), platform.machine()
    return f"{OS_NAMES.get(system, system.lower())}-{ARCH_NAMES.get(machine, machine)}"


def sniff(head):
    """(os, arch) for a program header this knows, else None."""
    if head[:4] == b"\x7fELF" and len(head) >= 20:
        order = "<" if head[5] == 1 else ">"
        return "linux", ELF_MACHINES.get(struct.unpack(order + "H", head[18:20])[0], "other")

    if head[:4] == b"\xcf\xfa\xed\xfe" and len(head) >= 8:
        return "macos", MACHO_CPUS.get(struct.unpack("<I", head[4:8])[0], "other")
    if head[:4] == b"\xca\xfe\xba\xbe":
        return "macos", "universal"

    if head[:2] == b"MZ" and len(head) >= 64:
        offset = struct.unpack("<I", head[60:64])[0]
        if head[offset:offset + 4] == b"PE\0\0":
            return "windows", PE_MACHINES.get(struct.unpack("<H", head[offset + 4:offset + 6])[0], "other")

    return None


def builds(path, native):
    """Checks every build `native` (platform key to path) declares and
    answers the platform keys, sorted. Refuses a build that's missing from
    the archive or whose header says it's for another platform."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())

        for key, rel in sorted(native.items()):
            if rel not in names:
                raise Refused(f"its {key} build {rel} isn't in the package")

            with archive.open(rel) as member:
                found = sniff(member.read(HEADER))
            if found is None:
                continue

            # Only the platforms this knows the formats of are held to them.
            os_name, _, arch = key.partition("-")
            if os_name not in OS_NAMES.values() or arch not in ARCH_NAMES.values():
                continue

            found_os, found_arch = found
            if found_os != os_name or found_arch not in ("universal", arch):
                raise Refused(f"its {key} build {rel} is a {found_os} {found_arch} program")

    return sorted(native)
