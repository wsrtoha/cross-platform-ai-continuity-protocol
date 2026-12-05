"""Minimal JSON Schema validator for the subset the continuity contracts use.

Adapted from the validator in the author's cross-platform-ai-message-bus reference
(Apache-2.0, same copyright holder); "minimum" was added for integer versions.
Supported keywords: type (including lists), const, enum, required, properties,
additionalProperties (false only), items, minItems, maxItems, minLength, maxLength,
pattern, minimum. Anything outside the subset raises instead of passing.
"""
import json
import re
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parent.parent / "contracts"
_SUPPORTED = {"$schema", "$id", "title", "description", "type", "const", "enum", "required", "properties",
              "additionalProperties", "items", "minItems", "maxItems", "minLength", "maxLength", "pattern",
              "minimum"}
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}
_CACHE = {}


def load(name: str) -> dict:
    if name not in _CACHE:
        _CACHE[name] = json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))
    return _CACHE[name]


def _is_type(value, t: str) -> bool:
    if t == "boolean":
        return isinstance(value, bool)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[t])


def validate(value, schema: dict, path: str = "$") -> list:
    """Return a list of error strings; an empty list means valid."""
    unknown = set(schema) - _SUPPORTED
    if unknown:
        raise ValueError(f"unsupported schema keywords at {path}: {sorted(unknown)}")
    errs = []
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, t) for t in types):
            return [f"{path}: expected {'/'.join(types)}"]
    if "const" in schema and (value != schema["const"] or type(value) is not type(schema["const"])):
        errs.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: not one of {schema['enum']}")
    if "minimum" in schema and _is_type(value, "number") and value < schema["minimum"]:
        errs.append(f"{path}: below {schema['minimum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: does not match {schema['pattern']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errs.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for i, v in enumerate(value):
                errs += validate(v, schema["items"], f"{path}[{i}]")
    if isinstance(value, dict):
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: missing {k}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for k in value:
                if k not in props:
                    errs.append(f"{path}: unexpected field {k}")
        for k, sub in props.items():
            if k in value:
                errs += validate(value[k], sub, f"{path}.{k}")
    return errs
