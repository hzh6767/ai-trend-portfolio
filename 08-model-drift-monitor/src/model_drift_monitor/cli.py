from __future__ import annotations

import argparse
import json
from pathlib import Path

from .monitor import monitor


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare offline baseline/current feature distributions")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="run built-in distributions")
    source.add_argument(
        "--input", type=Path, help="JSON containing baseline, current and optional thresholds"
    )
    parser.add_argument("--bins", type=int, default=10)
    parser.add_argument(
        "--fail-on-drift", action="store_true", help="exit with code 3 when drift is detected"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.demo:
            data = {
                "baseline": {
                    "latency_ms": [100, 110, 105, 95, 120, 100],
                    "region": ["us", "us", "eu", "us", "eu", "us"],
                },
                "current": {
                    "latency_ms": [102, 108, 111, 107, 105, 109],
                    "region": ["apac", "apac", "us", "apac", "us", "apac"],
                },
                "thresholds": {"latency_ms": 0.1, "region": 0.05},
            }
        else:
            data = json.loads(args.input.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or set(data) - {"baseline", "current", "thresholds"}:
                raise ValueError("expected baseline, current and optional thresholds")
        report = monitor(data["baseline"], data["current"], thresholds=data.get("thresholds"), bins=args.bins)
    except (ValueError, OSError, KeyError, RecursionError, OverflowError) as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"invalid input: {exc}")
        return 2
    if args.json:
        print(json.dumps(report.as_dict(), indent=2, sort_keys=True))
    else:
        for metric in report.metrics:
            print(
                f"{metric.feature}: {metric.status} score={metric.score:.4f} threshold={metric.threshold:.4f}"
            )
    return 3 if args.fail_on_drift and report.drifted else 0
