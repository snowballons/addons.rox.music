"""Reading what people write: catalog.json, the entries and the removed list.

An entry is checked against schema/entry.schema.json by a small reader of
the parts of JSON Schema that file uses, so the schema an editor checks
against and the one the build checks against are the same file. Every
error names the file and the field, and says what the field takes.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import kinds


class Refused(Exception):
    """A problem an author or a maintainer can act on. The build collects
    them and fails once with all of them."""


@dataclass
class Config:
    title: str
    origin: str
    repository: str
    forges: dict
    rox: dict
    policy: dict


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
    data = read_json(Path(root) / "catalog.json")
    return Config(
        title=data["title"],
        origin=data["origin"].rstrip("/"),
        repository=data["repository"],
        forges=data["forges"],
        rox=data["rox"],
        policy=data["policy"],
    )


def load_schema(root):
    return read_json(Path(root) / "schema" / "entry.schema.json")


def load_removed(root):
    """Ids that were listed once and are never given out again."""
    path = Path(root) / "removed.json"
    if not path.exists():
        return {}

    removed = {}
    for item in read_json(path):
        removed[item["id"]] = item
    return removed


def load_entries(root, schema, entries_dir=None):
    """Every entries/*.json, checked, or every *.json in `entries_dir`.
    Answers the entries and the problems, so one bad file doesn't hide the
    others."""
    entries, problems = {}, []

    for path in sorted((Path(entries_dir) if entries_dir else Path(root) / "entries").glob("*.json")):
        # A link could read a file from anywhere on the machine the build
        # runs on.
        if path.is_symlink() or not path.is_file():
            problems.append(f"{path.name}: an entry has to be a plain file")
            continue

        try:
            data = read_json(path)
        except Refused as e:
            problems.append(str(e))
            continue

        errors = validate(data, schema)
        if errors:
            problems.extend(f"{path.name}: {error}" for error in errors)
            continue

        if path.stem != data["id"]:
            problems.append(f"{path.name}: the file has to be named {data['id']}.json, after its id")
            continue

        # The kind decides the file, and rox's client drops an entry whose
        # file is another kind's, so this is refused before any fetch.
        wrong = [
            f"{path.name}: versions[{n}].asset: {why}"
            for n, version in enumerate(data["versions"])
            if (why := kinds.wrong_asset(data["kind"], version["asset"]))
        ]
        if wrong:
            problems.extend(wrong)
            continue

        # The schema's pattern lets these through, and each part becomes a
        # folder name when an asset is read from a local folder.
        named = [data["source"]] + ([data["moved_from"]] if "moved_from" in data else [])
        if any(part in (".", "..") for source in named for part in split_source(source)[1:]):
            problems.append(f"{path.name}: an owner or a repository can't be . or ..")
            continue

        entries[data["id"]] = Entry(path, data)

    return entries, problems


def validate(value, schema, where=""):
    """The JSON Schema keywords schema/entry.schema.json uses, and no
    others. A keyword this doesn't know is an error in the schema, so a
    schema edit can't quietly stop being checked."""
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
    """`forge:owner/repo` as its three parts."""
    forge, rest = source.split(":", 1)
    owner, repo = rest.split("/", 1)
    return forge, owner, repo
