"""Validate agent tool contracts and invocations without executing tools."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_TYPES = {"string", "integer", "number", "boolean", "array", "object"}
_SHELL_RE = re.compile(r"(?:&&|\|\||[;&|`]|\\x00|\x00|\$\(|\n)")


@dataclass(frozen=True)
class ToolContract:
    name: str
    description: str
    parameters: dict[str, dict[str, Any]]
    required: tuple[str, ...] = ()
    allow_extra: bool = False

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ToolContract:
        if not isinstance(data, Mapping):
            raise ValueError("contract must be an object")  # noqa: TRY004 - invalid JSON document
        unknown = set(data) - {"name", "description", "parameters", "required", "allow_extra"}
        if unknown:
            raise ValueError(f"unknown contract field(s): {sorted(map(str, unknown))}")
        required = data.get("required", ())
        if not isinstance(required, (tuple, list)):
            raise ValueError("required must be an array of parameter names")  # noqa: TRY004 - input schema
        contract = cls(
            name=data.get("name", ""),
            description=data.get("description", ""),
            parameters=data.get("parameters", {}),
            required=tuple(required),
            allow_extra=data.get("allow_extra", False),
        )
        errors = validate_contract(contract)
        if errors:
            raise ValueError("; ".join(errors))
        return contract


@dataclass(frozen=True)
class CheckResult:
    valid: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {"valid": self.valid, "errors": list(self.errors), "warnings": list(self.warnings)}


def validate_contract(contract: ToolContract) -> tuple[str, ...]:
    errors: list[str] = []
    if not isinstance(contract.name, str) or not contract.name.strip():
        errors.append("name must not be empty")
    if not isinstance(contract.description, str):
        errors.append("description must be a string")
    if not isinstance(contract.allow_extra, bool):
        errors.append("allow_extra must be a boolean")
    if not isinstance(contract.parameters, dict):
        errors.append("parameters must be an object")
        return tuple(errors)
    if any(not isinstance(name, str) or not name.strip() for name in contract.parameters):
        errors.append("parameter names must be non-empty strings")
    for name, schema in contract.parameters.items():
        if not isinstance(schema, dict):
            errors.append(f"{name}: schema must be an object")
            continue
        fields = {"type", "enum", "minLength", "minimum", "description"}
        if set(schema) - fields:
            errors.append(f"{name}: unsupported schema keyword")
        kind = schema.get("type")
        if not isinstance(kind, str) or kind not in _TYPES:
            errors.append(f"{name}: unsupported type {kind!r}")
            continue
        if "enum" in schema:
            choices = schema["enum"]
            if not isinstance(choices, list) or not choices:
                errors.append(f"{name}: enum must be a non-empty list")
            elif any(not _type_matches(choice, kind) for choice in choices):
                errors.append(f"{name}: every enum value must match type {kind}")
        if "minimum" in schema and (kind not in ("number", "integer") or not _number(schema["minimum"])):
            errors.append(f"{name}: minimum requires a finite number and numeric type")
        if "minLength" in schema and (
            kind != "string" or type(schema["minLength"]) is not int or schema["minLength"] < 0
        ):
            errors.append(f"{name}: minLength requires a non-negative integer and string type")
    if not isinstance(contract.required, (tuple, list)) or any(
        not isinstance(name, str) for name in contract.required
    ):
        errors.append("required must be an array of parameter names")
    else:
        unknown_required = sorted(set(contract.required) - set(contract.parameters))
        if unknown_required:
            errors.append("required contains unknown parameter(s): " + ", ".join(unknown_required))
    return tuple(errors)


def _number(value: Any) -> bool:
    return type(value) is int or (isinstance(value, float) and math.isfinite(value))


def _type_matches(value: Any, kind: str) -> bool:
    if kind == "number":
        return _number(value)
    types = {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}
    return type(value) is types[kind]


def check_invocation(contract: ToolContract, arguments: Mapping[str, Any]) -> CheckResult:
    errors = list(validate_contract(contract))
    warnings: list[str] = []
    if errors:
        return CheckResult(False, tuple(errors), ())
    if not isinstance(arguments, Mapping) or any(not isinstance(key, str) for key in arguments):
        return CheckResult(False, tuple(errors + ["arguments must be an object"]), tuple(warnings))
    missing = sorted(set(contract.required) - set(arguments))
    errors.extend(f"missing required parameter: {name}" for name in missing)
    if not contract.allow_extra:
        errors.extend(
            f"unknown parameter: {name}" for name in sorted(set(arguments) - set(contract.parameters))
        )
    for name, value in arguments.items():
        schema = contract.parameters.get(name)
        if schema is None:
            continue
        kind = schema.get("type")
        if not _type_matches(value, kind):
            errors.append(f"{name}: expected {kind}")
            continue
        if "enum" in schema and value not in schema["enum"]:
            errors.append(f"{name}: value is not allowed")
        if isinstance(value, str):
            if len(value) < schema.get("minLength", 0):
                errors.append(f"{name}: string is shorter than minLength")
            if _SHELL_RE.search(value):
                warnings.append(f"{name}: shell metacharacters detected")
            if name.lower().endswith(("path", "file", "filename")) and (
                ".." in value.replace("\\", "/").split("/") or value.startswith(("/", "\\"))
            ):
                warnings.append(f"{name}: path traversal or absolute path detected")
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and "minimum" in schema
            and value < schema["minimum"]
        ):
            errors.append(f"{name}: value is below minimum")
    return CheckResult(not errors, tuple(errors), tuple(warnings))
