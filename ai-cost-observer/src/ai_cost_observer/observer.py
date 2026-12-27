from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal

DEFAULT_PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "claude-3-5-haiku": (0.80, 4.00),
    "gemini-2.0-flash": (0.10, 0.40),
}


def estimate_tokens(text: str) -> int:
    """Provider-neutral character estimate; never returns zero for non-empty text."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _token_count(value: object, fallback_text: str) -> int:
    """Use an explicit token count when provided, otherwise estimate from text."""
    if value is None:
        return estimate_tokens(fallback_text)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        return int(value)
    raise ValueError("token counts must be whole numbers")


def _amount(value: object, name: str) -> Decimal:
    if type(value) not in (int, float) or value < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    try:
        if math.isfinite(value):
            return Decimal(str(value))
    except OverflowError:
        pass
    raise ValueError(f"{name} must be a finite non-negative number")


def _price(model: str, prices: dict[str, tuple[float, float]]) -> tuple[Decimal, Decimal]:
    if not isinstance(prices, dict) or model not in prices:
        raise ValueError(f"unknown model price: {model}")
    pair = prices[model]
    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
        raise ValueError(f"expected two prices for {model}")
    return _amount(pair[0], "input rate"), _amount(pair[1], "output rate")


def _display(value: Decimal) -> float:
    if not math.isfinite(float(value)):
        raise ValueError("cost exceeds reportable range")
    return round(float(value), 8)


def summarize(
    records: Iterable[dict],
    *,
    budget: float | None = None,
    prices: dict[str, tuple[float, float]] | None = None,
) -> dict:
    table = DEFAULT_PRICES if prices is None else prices
    limit = _amount(budget, "budget") if budget is not None else None
    first_over_budget = None
    total = Decimal(0)
    calls = 0
    by_model = defaultdict(lambda: {"calls": 0, "tokens": 0, "cost": Decimal(0)})
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("each record must be a JSON object")  # noqa: TRY004 - invalid JSONL record
        model = str(record.get("model") or "")
        prompt = str(record.get("prompt") or "")
        completion = str(record.get("completion") or "")
        input_tokens = _token_count(record.get("input_tokens"), prompt)
        output_tokens = _token_count(record.get("output_tokens"), completion)
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("token counts must be non-negative")
        in_rate, out_rate = _price(model, table)
        cost = (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000
        calls += 1
        total += cost
        if limit is not None and total > limit and first_over_budget is None:
            first_over_budget = calls
        item = by_model[model]
        item["calls"] += 1
        item["tokens"] += input_tokens + output_tokens
        item["cost"] += cost
    for item in by_model.values():
        item["cost"] = _display(item["cost"])
    result = {"calls": calls, "total_cost": _display(total), "by_model": dict(by_model)}
    if limit is not None:
        result["budget"] = budget
        result["within_budget"] = total <= limit
        result["first_over_budget_call"] = first_over_budget
        result["remaining"] = _display(limit - total)
    return result
