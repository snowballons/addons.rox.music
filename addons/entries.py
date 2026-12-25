import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import kinds


class Refused(Exception):
    pass


@dataclass
class Config:
    title: str
    origin: str
    repository: str
    forges: dict
    rox: dict
    policy: dict
    hero: dict = field(default_factory=dict)


@dataclass
class Entry:
    path: Path
    data: dict
    id: str = field(init=False)

    def __post_init__(self):
        self.id = self.data["id"]

    @property
    def kind(self):
        return self.data["kind"]

    @property
    def key(self):
        return kinds.package(self.kind, self.id)

    @property
    def source(self):
        return self.data["source"]

    @property
    def versions(self):
        return self.data["versions"]


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise Refused(f"{path}: isn't valid JSON: {e}") from None


def load_config(root):
    data = read_json(Path(root) / "addons.json")
    return Config(
        title=data["title"],
        origin=data["origin"].rstrip("/"),
        repository=data["repository"],
        forges=data["forges"],
        rox=data["rox"],
        policy=data["policy"],
        hero=data.get("hero", {}),
    )


def load_schema(root):
    return read_json(Path(root) / "schema" / "entry.schema.json")


def load_removed(root):
    path = Path(root) / "removed.json"
    if not path.exists():
        return {}

    removed = {}
    for n, item in enumerate(read_json(path)):
        name = item.get("package") if isinstance(item, dict) else None
        if kinds.split(name) is None:
            raise Refused(f"removed.json: item {n} has to name its package as <kind>/<id>, like renderer/someone-glow")
        removed[name] = item
    return removed


def load_entries(root, schema, entries_dir=None):
    base = Path(entries_dir) if entries_dir else Path(root) / "entries"
    entries, problems = {}, []

    *rest, last = kinds.KINDS
    listed = f"{', '.join(rest)} and {last}"

    for folder in sorted(base.glob("*")):
        if folder.name not in kinds.KINDS or folder.is_symlink() or not folder.is_dir():
            problems.append(f"{folder.name}: entries go in a folder named for their kind, and the kinds listed here are {listed}")
            continue

        for path in sorted(folder.glob("*.json")):
            entry, why = load_entry(path, folder.name, schema)
            if entry:
                entries[entry.key] = entry
            problems.extend(why)

    return entries, problems


def load_entry(path, kind, schema):
    rel = f"{kind}/{path.name}"

    # A link could read any file on the build machine.
    if path.is_symlink() or not path.is_file():
        return None, [f"{rel}: an entry has to be a plain file"]

    try:
        data = read_json(path)
    except Refused as e:
        return None, [str(e)]

    errors = validate(data, schema)
    if errors:
        return None, [f"{rel}: {error}" for error in errors]

    # The path is the package's name everywhere else, so an entry can't claim another kind or id.
    if data["kind"] != kind:
        return None, [f"{rel}: its kind is {data['kind']}, so it goes in {data['kind']}/; move it there or set kind to {kind}"]
    if path.stem != data["id"]:
        return None, [f"{rel}: the file has to be named {data['id']}.json, after its id, or the id set to {path.stem}"]

    wrong = [
        f"{rel}: versions[{n}].asset: {why}"
        for n, version in enumerate(data["versions"])
        if (why := kinds.wrong_asset(data["kind"], version["asset"]))
    ]
    if wrong:
        return None, wrong

    if "platforms" in data and not kinds.of(data["kind"]).runs:
        return None, [f"{rel}: platforms is for a renderer or a plugin, and a {data['kind']} opens on every platform; take it out"]
    if "unstable" in data and not kinds.of(data["kind"]).runs:
        return None, [f"{rel}: unstable is for a renderer or a plugin, and a {data['kind']} has no platforms to name; take it out"]

    # The schema allows . and .., and each part becomes a folder name under --assets.
    named = [data["source"]] + ([data["moved_from"]] if "moved_from" in data else [])
    if any(part in (".", "..") for source in named for part in split_source(source)[1:]):
        return None, [f"{rel}: an owner or a repository can't be . or .."]

    return Entry(path, data), []


def author_of(source):
    _, owner, _ = split_source(source)
    return re.sub(r"[^a-z0-9]", "-", owner.lower())


def unauthored(entry):
    prefix = author_of(entry.source) + "-"
    if entry.id.startswith(prefix) and len(entry.id) > len(prefix):
        return None
    return (
        f"a new id starts with its author: this one has to start with {prefix} (the owner of {entry.source}, "
        "lowercased, with anything but a-z and 0-9 made a hyphen), then a name"
    )


def validate(value, schema, where=""):
    known = {
        "$schema", "$id", "title", "description", "type", "required",
        "additionalProperties", "properties", "pattern", "enum", "minLength",
        "maxLength", "minItems", "maxItems", "uniqueItems", "items",
    }
    unknown = set(schema) - known
    if unknown:
        raise ValueError(f"the schema uses {sorted(unknown)}, which the build doesn't check")

    name = where or "the entry"
    hint = schema.get("description")
    said = f" ({hint})" if hint else ""

    kind = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "boolean": bool}
    if kind and not isinstance(value, types[kind]):
        return [f"{name} has to be a {kind}{said}"]

    errors = []

    if kind == "object":
        for key in schema.get("required", []):
            if key not in value:
                sub = schema["properties"][key].get("description", "")
                errors.append(f"{join(where, key)} is missing" + (f" ({sub})" if sub else ""))

        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                errors.extend(validate(item, properties[key], join(where, key)))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{join(where, key)} isn't a field an entry has")

    if kind == "array":
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{name} needs at least {schema['minItems']} item{said}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{name} takes at most {schema['maxItems']} items{said}")
        if schema.get("uniqueItems") and len({json.dumps(v, sort_keys=True) for v in value}) < len(value):
            errors.append(f"{name} names something twice")
        for n, item in enumerate(value):
            errors.extend(validate(item, schema.get("items", {}), f"{name}[{n}]"))

    if kind == "string":
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{name} can't be empty{said}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{name} runs past {schema['maxLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{name} {json.dumps(value)} isn't in the form it takes{said}")

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{name} is one of {', '.join(schema['enum'])}, not {json.dumps(value)}")

    return errors


def join(where, key):
    return f"{where}.{key}" if where else key


def split_source(source):
    forge, rest = source.split(":", 1)
    owner, repo = rest.split("/", 1)
    return forge, owner, repo
