"""What each kind of package ships as: its file's extension and the name of
the manifest at the archive's root. Every part of the build asks here, so
no other file spells one out.

The table is rox's own, from `rox_package::kind::Kind` for a renderer and
a plugin and `Kind::ext` in rox-net's catalog client for all four. rox
refuses a package under another kind's names, and its client drops an
index entry whose file's extension isn't its kind's.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    name: str
    ext: str
    manifest: str
    # A renderer and a plugin carry a program, with a tier and a consent
    # card. A workspace and an object run nothing of their own.
    runs: bool


KINDS = {
    "workspace": Kind("workspace", "roxw", "workspace.json", runs=False),
    "renderer": Kind("renderer", "roxr", "renderer.json", runs=True),
    "plugin": Kind("plugin", "roxp", "plugin.json", runs=True),
    "object": Kind("object", "roxo", "object.json", runs=False),
}


def of(name):
    return KINDS[name]


def of_file(name):
    """The kind a file name's extension says, case folded as rox does, or
    None for a file that's no package."""
    _, dot, ext = str(name).rpartition(".")
    if not dot:
        return None
    return next((kind for kind in KINDS.values() if kind.ext == ext.lower()), None)


def runs(report):
    """Whether rox's report is on a package that carries a program."""
    kind = of_file("." + str(report.get("format", "")))
    return kind is not None and kind.runs


def wrong_asset(kind_name, asset):
    """Why an asset can't be its entry's kind's file, in words that say what
    to change, or None when its extension is the kind's."""
    kind = of(kind_name)
    if of_file(asset) == kind:
        return None

    found = of_file(asset)
    said = f"a {found.name}'s file (.{found.ext})" if found else "no package file rox opens"
    other = f", or set kind to {found.name} if that's what it is" if found else ""
    return (
        f"{asset} is {said}, and a {kind.name} ships as a .{kind.ext} file with a {kind.manifest} manifest. "
        f"Name the .{kind.ext} the release holds{other}"
    )
