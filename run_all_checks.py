"""Run each standalone project against its own source tree and local fixtures."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent


def run(project: Path, *args: str, expected: int = 0, capture: bool = False) -> str:
    command = [sys.executable, "-m", *args]
    result = subprocess.run(
        command,
        cwd=project,
        env={**os.environ, "PYTHONPATH": str(project / "src"), "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.PIPE if capture else None,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != expected:
        if result.stdout:
            print(result.stdout)
        raise SystemExit(f"{project.name} {args[0]} expected exit {expected}, got {result.returncode}")
    return result.stdout or ""


def main() -> None:
    with TemporaryDirectory(prefix="portfolio-checks-") as folder:

        def fixture(name: str, data: dict) -> str:
            path = Path(folder) / name
            path.write_text(json.dumps(data) + "\n", encoding="utf-8")
            return str(path)

        schema = fixture("schema.json", {"type": "object", "required": ["answer"]})
        response = fixture("answer.json", {"answer": "ok"})
        log = fixture("requests.jsonl", {"model": "gpt-4o-mini", "input_tokens": 1})
        trace = fixture("trace.jsonl", {"trace_id": "a", "started_at_ms": 0, "ended_at_ms": 1})
        demos = {
            "rag-eval-kit": (["--demo", "--json"], "metrics", 0),
            "prompt-injection-firewall": (["--demo", "--json", "--omit-text"], "blocked", 2),
            "llm-router-lab": (["--demo", "--json"], "selected_model", 0),
            "structured-output-guard": (["--schema", schema, "--response", response], "valid", 0),
            "ai-cost-observer": (["--input", log, "--budget", "1"], "within_budget", 0),
            "agent-trace-analyzer": (["--input", trace], "events", 0),
            "pii-redactor": (["--text", "name@example.org"], "count", 0),
            "07-semantic-cache-sim": (["--demo", "--json"], "stats", 0),
            "08-model-drift-monitor": (["--demo", "--json"], "metrics", 0),
            "09-tool-contract-checker": (["--demo", "--json"], "valid", 0),
        }
        for name, (args, key, expected) in demos.items():
            project = ROOT / name
            (entrypoint,) = (project / "src").glob("*/__main__.py")
            package = entrypoint.parent.name
            print(f"== {name} ==", flush=True)
            run(project, "unittest", "discover", "-s", "tests", "-v")
            run(project, "compileall", "-q", "src", "tests")
            output = run(project, package, *args, expected=expected, capture=True)
            if not json.loads(output).get(key):
                raise SystemExit(f"{name} CLI did not return the expected {key} field")
            print(f"{package} CLI passed (exit {expected})")
        # Verify failure exit codes alongside the successful demos.
        failures = [
            ("ai-cost-observer", ["--input", log, "--budget", "0"], 3, "first_over_budget_call"),
            ("agent-trace-analyzer", ["--input", log], 2, "error"),
            ("structured-output-guard", ["--schema", schema, "--response", trace], 2, "error"),
            ("09-tool-contract-checker", ["--demo", "--arguments", "{}"], 2, "errors"),
            ("08-model-drift-monitor", ["--demo", "--json", "--fail-on-drift"], 3, "drifted"),
        ]
        for name, args, code, key in failures:
            project = ROOT / name
            (entrypoint,) = (project / "src").glob("*/__main__.py")
            output = run(project, entrypoint.parent.name, *args, expected=code, capture=True)
            if not json.loads(output).get(key):
                raise SystemExit(f"{name} missing error detail {key}")
        print(f"All {len(demos)} project checks and {len(failures)} negative CLI cases passed.")
        skill = ROOT / "skills" / "wide-web-search"
        print("== wide-web-search (offline) ==", flush=True)
        run(skill, "unittest", "discover", "-s", "tests", "-t", ".", "-v")
        run(skill, "compileall", "-q", "src", "scripts", "tests")
        report = Path(folder) / "search-demo"
        summary = run(skill, "wide_web_search", "demo", "--out", str(report), "--json", capture=True)
        if json.loads(summary)["counts"]["urls"] != 2 or not (report / "report.html").is_file():
            raise SystemExit("wide-web-search synthetic report is incomplete")
        print("Wide Web Search offline suite and demo passed.")


if __name__ == "__main__":
    main()
