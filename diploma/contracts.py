"""Validate the closed JSON Schema subset used by our versioned contracts.

No third party dependencies or remote references. This is not a general-purpose
JSON Schema implementation: only keywords present in contracts.schema.json are
supported; unsupported keywords cause an error, rather than being ignored.
"""

import hashlib
import json
from pathlib import Path
import re


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas/diploma/v1/contracts.schema.json"
KEYWORDS = {
    "$ref", "$schema", "$id", "$defs", "title", "description", "type",
    "properties", "required", "additionalProperties", "items", "minItems",
    "uniqueItems", "minLength", "pattern", "minimum", "enum", "const",
}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool,
         "integer": int, "null": type(None)}


def canonical_bytes(value):
    """Project canonical JSON: UTF-8, sorted keys, compact separators, no NaN."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def source_digest(source):
    """Hash source content/identity, excluding the envelope and its own digest."""
    return digest({key: source[key] for key in
                   ("source_id", "source_version", "text", "requirements")})


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"non-finite JSON number: {value}")


def parse_json(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_reject_constant)


def load_json(path):
    return parse_json(Path(path).read_text(encoding="utf-8"))


def _check_schema(node, root):
    unknown = set(node) - KEYWORDS
    if unknown:
        raise ValueError(f"unsupported schema keywords: {sorted(unknown)}")
    if "$ref" in node:
        reference = node["$ref"]
        if not reference.startswith("#/$defs/") or reference[8:] not in root["$defs"]:
            raise ValueError(f"unsupported schema reference: {reference}")
    for value in node.get("properties", {}).values():
        _check_schema(value, root)
    if "items" in node:
        _check_schema(node["items"], root)


def _validate(value, schema, root, path, errors):
    if "$ref" in schema:
        schema = root["$defs"][schema["$ref"][8:]]
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(type(value) is TYPES[kind] for kind in kinds):
        errors.append({"code": "SCHEMA", "path": path,
                       "message": f"expected type {kinds}"})
        return

    def error(message):
        errors.append({"code": "SCHEMA", "path": path, "message": message})

    if "const" in schema and value != schema["const"]:
        error(f"expected constant {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        error(f"expected one of {schema['enum']}")
    if type(value) is dict:
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                error(f"missing field {key}")
        if schema.get("additionalProperties") is False:
            for key in sorted(set(value) - set(properties)):
                error(f"unknown field {key}")
        for key in value.keys() & properties.keys():
            _validate(value[key], properties[key], root, f"{path}.{key}", errors)
    elif type(value) is list:
        if len(value) < schema.get("minItems", 0):
            error(f"expected at least {schema['minItems']} items")
        if schema.get("uniqueItems") and len({canonical_bytes(v) for v in value}) != len(value):
            error("duplicate array entries")
        for index, item in enumerate(value):
            if "items" in schema:
                _validate(item, schema["items"], root, f"{path}[{index}]", errors)
    elif type(value) is str:
        if len(value) < schema.get("minLength", 0):
            error(f"expected at least {schema['minLength']} characters")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            error(f"does not match {schema['pattern']}")
    elif type(value) is int and "minimum" in schema and value < schema["minimum"]:
        error(f"expected at least {schema['minimum']}")


def validate_contract(name, value):
    """Return structured errors; accept JSON data only, with strict scalar types."""
    root = load_json(SCHEMA_PATH)
    for definition in root["$defs"].values():
        _check_schema(definition, root)
    if name not in {"source", "review", "tasks", "tests", "gates"}:
        raise ValueError(f"unknown contract: {name}")
    errors = []
    try:
        canonical_bytes(value)
        _validate(value, root["$defs"][name], root, name, errors)
    except (TypeError, ValueError, RecursionError) as exc:
        errors.append({"code": "SCHEMA", "path": name, "message": str(exc)})
    return sorted(errors, key=lambda e: (e["path"], e["message"]))
