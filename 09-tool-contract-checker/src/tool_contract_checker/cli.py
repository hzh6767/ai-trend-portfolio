"""Check local contracts without dispatching any tool."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from .checker import ToolContract, check_invocation


def _object(pairs: list[tuple[str, object]]) -> dict:
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate key: {key!r}")
        data[key] = value
    return data


def _number(text: str) -> float:
    result = float(text)
    if not math.isfinite(result):
        raise ValueError("non-finite JSON number")
    return result


def _parse(text: str):
    return json.loads(text, object_pairs_hook=_object, parse_float=_number, parse_constant=_number)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check an agent tool invocation against a local contract")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--contract", type=Path, help="read a JSON contract from this file")
    payload = parser.add_mutually_exclusive_group()
    payload.add_argument("--arguments", help="inline JSON object")
    payload.add_argument("--arguments-file", type=Path, help="read JSON arguments from this file")
    parser.add_argument("--json", action="store_true", help="emit JSON (the default output format)")
    args = parser.parse_args(argv)
    try:
        if args.demo:
            contract = ToolContract(
                "read_report",
                "Read a report",
                {"path": {"type": "string", "minLength": 1}, "limit": {"type": "integer", "minimum": 1}},
                ("path",),
            )
        else:
            contract = ToolContract.from_dict(_parse(args.contract.read_text(encoding="utf-8")))
        if args.arguments_file is not None:
            arguments = _parse(args.arguments_file.read_text(encoding="utf-8"))
        elif args.arguments is not None:
            arguments = _parse(args.arguments)
        elif args.demo:
            arguments = {"path": "reports/today.csv", "limit": 10}
        else:
            raise ValueError("provide --arguments or --arguments-file")
        result = check_invocation(contract, arguments).as_dict()
    except (OSError, ValueError, RecursionError) as exc:
        result = {"valid": False, "errors": [str(exc)], "warnings": []}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["valid"] else 2
