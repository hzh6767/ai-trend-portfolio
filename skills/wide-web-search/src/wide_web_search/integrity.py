"""Check saved report bytes locally. The manifest is not a publisher signature."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .storage import write_json

SCHEMA = 1
MANIFEST = "manifest.json"
CORE = ("audit.json", "hits.jsonl")
FILES = CORE + (
    "results.jsonl",
    "report.md",
    "report.html",
    "queries.txt",
    "pending.txt",
    "weak.txt",
)


def measure(path: Path) -> dict:
    value = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(128 * 1024), b""):
            size += len(block)
            value.update(block)
    return {"bytes": size, "sha256": value.hexdigest()}


def seal(folder: Path):
    """Write the manifest last so mixed generations can be detected."""
    files = {name: measure(folder / name) for name in FILES}
    write_json(folder / MANIFEST, {"schema": SCHEMA, "files": files})


def verify(folder: Path, *, core_only=False) -> dict:
    # Only check fixed report names. Paths supplied by an input manifest
    # never become filesystem operations.
    result = {
        "ok": False,
        "status": "missing_manifest",
        "files": {},
        "note": "Checks local bytes only. Source authenticity and search coverage require separate review.",
    }
    path = folder / MANIFEST
    if not path.exists():
        return result
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("manifest too large")
        data = json.loads(raw)
        if not isinstance(data, dict) or type(data.get("schema")) is not int:
            raise ValueError("invalid schema")
        if data["schema"] != SCHEMA or not isinstance(data.get("files"), dict):
            raise ValueError("unsupported manifest")
    except (OSError, ValueError, UnicodeError, RecursionError):
        result["status"] = "invalid_manifest"
        return result

    for name in (CORE if core_only else FILES):
        expected = data["files"].get(name)
        if (
            not isinstance(expected, dict)
            or type(expected.get("bytes")) is not int
            or not isinstance(expected.get("sha256"), str)
        ):
            state = "missing_entry"
        else:
            try:
                current = measure(folder / name)
                state = "ok" if current == expected else "changed"
            except FileNotFoundError:
                state = "missing"
            except OSError:
                state = "unreadable"
        result["files"][name] = state
    result["ok"] = all(status == "ok" for status in result["files"].values())
    result["status"] = "verified" if result["ok"] else "mismatch"
    return result


def check_core(folder: Path) -> bool:
    """Return False for a legacy folder. A marked export also needs its manifest."""
    report = verify(folder, core_only=True)
    if report["status"] == "missing_manifest":
        return False
    if not report["ok"]:
        issues = [f"{name} {value}" for name, value in report["files"].items() if value != "ok"]
        raise ValueError("incomplete or changed report · " + (", ".join(issues) or report["status"]))
    return True
