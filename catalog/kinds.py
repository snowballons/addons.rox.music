from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    name: str
    ext: str
    manifest: str
    runs: bool


# rox's own table: rox_package::kind::Kind, and Kind::ext in rox-net's catalog client.
KINDS = {
    "workspace": Kind("workspace", "roxw", "workspace.json", runs=False),
    "renderer": Kind("renderer", "roxr", "renderer.json", runs=True),
    "plugin": Kind("plugin", "roxp", "plugin.json", runs=True),
    "object": Kind("object", "roxo", "object.json", runs=False),
}


def of(name):
    return KINDS[name]


def of_file(name):
    _, dot, ext = str(name).rpartition(".")
    if not dot:
        return None
    return next((kind for kind in KINDS.values() if kind.ext == ext.lower()), None)


def runs(report):
    kind = of_file("." + str(report.get("format", "")))
    return kind is not None and kind.runs


def wrong_asset(kind_name, asset):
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
