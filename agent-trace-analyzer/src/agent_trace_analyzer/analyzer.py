from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    position = (len(values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    return round(values[lower] + (values[upper] - values[lower]) * (position - lower), 3)


def _timestamp(value: object) -> float:
    if isinstance(value, bool):
        raise TypeError("boolean timestamp")
    return float(value)


def analyze(records: Iterable[dict]) -> dict:
    durations: list[float] = []
    errors = 0
    events = 0
    tools: Counter[str] = Counter()
    traces: Counter[str] = Counter()
    for record in records:
        events += 1
        try:
            duration = _timestamp(record["ended_at_ms"]) - _timestamp(record["started_at_ms"])
            if not math.isfinite(duration):
                raise ValueError("non-finite duration")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("each event needs numeric started_at_ms and ended_at_ms") from exc
        if duration < 0:
            raise ValueError("ended_at_ms cannot precede started_at_ms")
        durations.append(duration)
        trace_id = "" if record.get("trace_id") is None else str(record["trace_id"]).strip()
        if trace_id:
            traces[trace_id] += 1
        if str(record.get("status", "")).lower() in {"error", "failed", "failure"}:
            errors += 1
        if record.get("event") == "tool_call" or record.get("tool"):
            tools[str(record.get("tool") or "unknown")] += 1
    durations.sort()
    result = {
        "events": events,
        "traces": len(traces),
        "error_rate": round(errors / events, 4) if events else 0.0,
        "latency_ms": {
            "p50": _percentile(durations, 0.50),
            "p95": _percentile(durations, 0.95),
            "max": durations[-1] if durations else 0.0,
        },
        "tool_calls": sum(tools.values()),
        "tools": dict(tools),
    }
    return result
