"""Small, explicit JSON output guard with no network or model dependency."""

from __future__ import annotations

import json
import math
import re
from typing import Any


class ValidationError(ValueError):
    """Raised when model output is not safe for the requested schema."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValidationError("non-finite JSON number")
    return value


def extract_json(text: str) -> Any:
    """Parse exactly one JSON document, accepting one fenced code block."""
    raw = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", raw, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        value = json.loads(
            raw,
            object_pairs_hook=_unique_object,
            parse_float=_finite_float,
            parse_constant=_finite_float,
        )
    except json.JSONDecodeError as exc:
        raise ValidationError(f"invalid JSON: {exc.msg} at character {exc.pos}") from exc
    except ValidationError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ValidationError("JSON number or nesting exceeds parser limits") from exc
    return value


_TYPES = {
    "array": list,
    "object": dict,
    "boolean": bool,
    "string": str,
    "integer": int,
    "number": (int, float),
    "null": type(None),
}
_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum"}
_ANNOTATIONS = {"title", "description", "$schema", "$id", "default", "examples"}


def _check_json(value: Any, path: str) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValidationError(f"{path}: object keys must be strings")
            _check_json(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _check_json(child, f"{path}[{index}]")
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValidationError(f"{path}: non-finite JSON number")
    elif value is not None and not isinstance(value, (str, int)):
        raise ValidationError(f"{path}: unsupported JSON value")


def _check_schema(schema: Any, path: str, root: bool) -> None:
    if not isinstance(schema, dict):
        raise ValidationError(f"{path}: schema must be an object")
    unknown = set(schema) - _KEYWORDS - _ANNOTATIONS
    if unknown:
        raise ValidationError(f"{path}: unsupported keyword(s): {', '.join(sorted(unknown))}")
    if root and not _KEYWORDS.intersection(schema):
        raise ValidationError(f"{path}: schema has no constraints")
    if "type" in schema and (not isinstance(schema["type"], str) or schema["type"] not in _TYPES):
        raise ValidationError(f"{path}: unsupported type")
    if "enum" in schema and (not isinstance(schema["enum"], list) or not schema["enum"]):
        raise ValidationError(f"{path}: enum must be a non-empty list")
    required = schema.get("required", [])
    if not isinstance(required, list) or any(not isinstance(k, str) for k in required):
        raise ValidationError(f"{path}: required must be a list of strings")
    if not isinstance(schema.get("additionalProperties", True), bool):
        raise ValidationError(f"{path}: additionalProperties must be a boolean")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        raise ValidationError(f"{path}: properties must be an object")
    for name, child in properties.items():
        _check_schema(child, f"{path}.{name}", False)
    if "items" in schema:
        _check_schema(schema["items"], f"{path}[]", False)


def _same_value(left: Any, right: Any) -> bool:
    # JSON booleans are distinct from numbers even inside arrays and objects.
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same_value(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_value(left[k], right[k]) for k in left)
    return left == right


def validate(value: Any, schema: dict[str, Any], path: str = "$", *, root: bool = True) -> Any:
    """Check the full schema before validating a JSON value, including optional fields."""
    try:
        _check_json(value, path)
        _check_json(schema, path)
        _check_schema(schema, path, root)
        _validate(value, schema, path)
    except RecursionError as exc:
        raise ValidationError(f"{path}: nesting exceeds validation limits") from exc
    return value


def _validate(value: Any, schema: dict[str, Any], path: str) -> None:
    if "enum" in schema and not any(_same_value(value, item) for item in schema["enum"]):
        raise ValidationError(f"{path}: value is not in enum")
    kind = schema.get("type")
    if kind is None:
        if {"properties", "required", "additionalProperties"}.intersection(schema):
            kind = "object"
        elif "items" in schema:
            kind = "array"
    if kind and (
        not isinstance(value, _TYPES[kind]) or (kind in ("number", "integer") and isinstance(value, bool))
    ):
        raise ValidationError(f"{path}: expected {kind}")
    if isinstance(value, dict):
        required = schema.get("required", [])
        missing = [key for key in required if key not in value]
        if missing:
            raise ValidationError(f"{path}: missing required field(s): {', '.join(missing)}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extras = sorted(set(value) - set(properties))
            if extras:
                raise ValidationError(f"{path}: unexpected field(s): {', '.join(extras)}")
        for key, child_schema in properties.items():
            if key in value:
                _validate(value[key], child_schema, f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _validate(item, schema["items"], f"{path}[{index}]")
