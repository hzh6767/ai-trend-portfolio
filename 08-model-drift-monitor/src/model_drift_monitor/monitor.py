"""Feature distribution drift calculations without third-party dependencies."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

_EPSILON = 1e-12


@dataclass(frozen=True)
class DriftMetric:
    feature: str
    kind: str
    score: float
    threshold: float
    status: str
    details: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "feature": self.feature,
            "kind": self.kind,
            "score": round(self.score, 8),
            "threshold": self.threshold,
            "status": self.status,
            "details": self.details,
        }


@dataclass(frozen=True)
class DriftReport:
    metrics: tuple[DriftMetric, ...]

    @property
    def drifted(self) -> tuple[str, ...]:
        return tuple(metric.feature for metric in self.metrics if metric.status == "drift")

    def as_dict(self) -> dict[str, Any]:
        return {"drifted": list(self.drifted), "metrics": [metric.as_dict() for metric in self.metrics]}


def _finite(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _is_numeric(values: Sequence[Any]) -> bool:
    return bool(values) and all(
        isinstance(value, (int, float)) and not isinstance(value, bool) for value in values
    )


def _histogram(values: Sequence[float], edges: Sequence[float]) -> list[int]:
    counts = [0] * (len(edges) - 1)
    cuts = edges[1:-1]
    for value in values:
        counts[bisect_right(cuts, value)] += 1
    return counts


def _psi(baseline: Sequence[int], current: Sequence[int]) -> float:
    base_total, current_total = sum(baseline), sum(current)
    score = 0.0
    for base_count, current_count in zip(baseline, current):
        base_rate = max(base_count / base_total, _EPSILON)
        current_rate = max(current_count / current_total, _EPSILON)
        score += (current_rate - base_rate) * math.log(current_rate / base_rate)
    return score


def _numeric_metric(
    feature: str, baseline: Sequence[float], current: Sequence[float], threshold: float, bins: int
) -> DriftMetric:
    low, high = min(baseline), max(baseline)
    if low == high:
        # A constant baseline collapses to one bin; widen the range with the
        # current window so a shifted population can still register as drift.
        low = min(low, min(current))
        high = max(high, max(current))
    if low == high:
        edges = [low - 0.5, high + 0.5]
    else:
        width = (high - low) / bins
        if not math.isfinite(width):
            raise ValueError(f"feature {feature!r} range exceeds histogram limits")
        edges = [low + width * index for index in range(bins)] + [high]
    base_counts = _histogram(baseline, edges)
    current_counts = _histogram(current, edges)
    score = _psi(base_counts, current_counts)
    return DriftMetric(
        feature,
        "numeric",
        score,
        threshold,
        "drift" if score >= threshold else "ok",
        {"baseline_counts": base_counts, "current_counts": current_counts},
    )


def _categorical_metric(
    feature: str, baseline: Sequence[Any], current: Sequence[Any], threshold: float
) -> DriftMetric:
    # Include the type so a True category cannot silently absorb a numeric 1.
    base = Counter((type(v).__name__, v) for v in baseline)
    recent = Counter((type(v).__name__, v) for v in current)
    categories = sorted(base.keys() | recent.keys(), key=lambda item: (item[0], repr(item[1])))
    score = 0.0
    for category in categories:
        p, q = base[category] / len(baseline), recent[category] / len(current)
        midpoint = (p + q) / 2
        if p:
            score += 0.5 * p * math.log(p / midpoint)
        if q:
            score += 0.5 * q * math.log(q / midpoint)
    details = {
        "categories": [repr(value) for _, value in categories],
        "baseline_counts": [base[category] for category in categories],
        "current_counts": [recent[category] for category in categories],
    }
    return DriftMetric(
        feature, "categorical", score, threshold, "drift" if score >= threshold else "ok", details
    )


def monitor(
    baseline: Mapping[str, Sequence[Any]],
    current: Mapping[str, Sequence[Any]],
    *,
    thresholds: Mapping[str, float] | None = None,
    bins: int = 10,
) -> DriftReport:
    """Compare same-named feature collections and return deterministic metrics."""
    if type(bins) is not int or not 2 <= bins <= 100_000:
        raise ValueError("bins must be an integer between 2 and 100000")
    for window in (baseline, current):
        if not isinstance(window, Mapping) or not window or any(not isinstance(k, str) for k in window):
            raise ValueError("windows must be non-empty mappings of named features")
        for key, values in window.items():
            if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
                raise ValueError(f"feature {key!r} must contain an array of values")  # noqa: TRY004 - input schema
            for value in values:
                if value is not None and type(value) not in (int, float, bool, str):
                    raise ValueError(f"feature {key!r} must contain scalar values")
                if type(value) in (int, float) and not _finite(value):
                    raise ValueError(f"feature {key!r} must contain finite numbers")
    if set(baseline) != set(current):
        missing = sorted(set(baseline) - set(current))
        extra = sorted(set(current) - set(baseline))
        raise ValueError(f"feature keys differ (missing={missing}, extra={extra})")
    if thresholds is None:
        thresholds = {}
    if not isinstance(thresholds, Mapping) or set(thresholds) - set(baseline):
        raise ValueError("thresholds must be a mapping of known features")
    metrics: list[DriftMetric] = []
    for feature in sorted(baseline):
        base_values, current_values = list(baseline[feature]), list(current[feature])
        if not base_values or not current_values:
            raise ValueError(f"feature {feature!r} must have non-empty baseline and current values")
        if _is_numeric(base_values) != _is_numeric(current_values):
            raise ValueError(f"feature {feature!r} changes type between windows")
        threshold = thresholds.get(feature, 0.2)
        if not _finite(threshold) or threshold < 0:
            raise ValueError("thresholds must be finite and non-negative")
        if _is_numeric(base_values):
            metrics.append(_numeric_metric(feature, base_values, current_values, threshold, bins))
        else:
            metrics.append(_categorical_metric(feature, base_values, current_values, threshold))
    return DriftReport(tuple(metrics))
