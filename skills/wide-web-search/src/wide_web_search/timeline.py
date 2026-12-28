"""Audit provider date filters against returned metadata without discarding leads."""

from __future__ import annotations

import calendar
import re
from collections import Counter, defaultdict
from datetime import date

from .batches import EVIDENCE_FIELDS, contribution, evidence

BOUNDARY = (
    "Window dates describe the provider field shown. Submission and catalog dates can differ "
    "from publication dates. Compare with non-window searches across the report. "
    "A changed snippet or date does not establish a change to the underlying page. "
    "Empty or completed requests do not establish full coverage."
)


def position(value: str, since: str, until: str) -> str:
    """Respect imprecise metadata. A year overlapping one month remains uncertain."""
    try:
        if re.fullmatch(r"[0-9]{4}", value):
            start = date(int(value), 1, 1)
            end = date(int(value), 12, 31)
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
            start = date.fromisoformat(value + "-01")
            end = start.replace(day=calendar.monthrange(start.year, start.month)[1])
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            start = end = date.fromisoformat(value)
        else:
            return "unknown"
    except (TypeError, ValueError):
        return "unknown"
    low = (since + "-01-01" if len(since) == 4 else since) or "0001-01-01"
    high = (until + "-12-31" if len(until) == 4 else until) or "9999-12-31"
    if end.isoformat() < low or start.isoformat() > high:
        return "outside"
    if start.isoformat() >= low and end.isoformat() <= high:
        return "inside"
    return "uncertain"


def _check(window, hit):
    kind = hit.get("date_kind", "published")
    if kind != window["date_kind"]:
        return "unknown"
    return position(hit.get("published", ""), window["since"], window["until"])


def _baseline(hits, broad_tasks):
    """Index comparison records once, even for URLs with many observations."""
    seen, samples = defaultdict(set), {}
    for h in hits:
        if h.get("task") in broad_tasks:
            key = h["result_id"]
            seen[key].add(evidence(h))
            samples.setdefault((key,), h)
            samples.setdefault((key, h["source"]), h)
            samples.setdefault((key, h["source"], h["query"]), h)
    return seen, samples


def _compare(hit, seen, samples):
    key = hit["result_id"]
    change = contribution(seen, key, evidence(hit))
    hit["window_change"] = change
    hit["window_only"] = change == "new_url"
    if change == "new_evidence":
        # Prefer the same provider and query. Return a local reference rather
        # than copying the entire comparison passage into each observation.
        peer = (
            samples.get((key, hit["source"], hit["query"]))
            or samples.get((key, hit["source"])) or samples[key,]
        )
        hit["comparison_hit_id"] = peer["id"]
        hit["different_fields"] = [
            k for k in EVIDENCE_FIELDS if hit.get(k, "") != peer.get(k, "")
        ]


def _changes(rows):
    return {
        "changes": dict(Counter(h["window_change"] for h in rows)),
        "updated_urls": len({h["result_id"] for h in rows if h["window_change"] == "new_evidence"}),
    }


def coverage(jobs, hits, capped):
    """Group by original batch, provider and actual bounds sent to the service."""
    # These are derived fields. Rebuilding or combining a report may change
    # the window IDs and which URLs are unique to the filtered lookups.
    for hit in hits:
        for key in ("window", "window_id", "window_match", "window_only", "window_change",
                    "comparison_hit_id", "different_fields"):
            hit.pop(key, None)
    by_task, groups = {}, {}
    batches, providers = {}, {}
    for job in jobs:
        job.pop("window_id", None)
        batch = job.get("batch", "")
        batches.setdefault(batch, len(batches))
        providers.setdefault((batch, job["source"]), len(providers))
        if not job.get("window"):
            continue
        win = job["window"]
        values = (job.get("batch", ""), job["source"], win["field"], win["since"], win["until"])
        if values not in groups:
            groups[values] = {
                "source": job["source"], **win,
                **({"batch": job["batch"]} if job.get("batch") else {}),
                "planned": 0, "attempts": 0, "completed": 0, "empty": 0, "cached": 0,
                "unresolved": 0, "capped": 0, "exhausted": 0,
            }
        group = groups[values]
        by_task[job["key"]] = (job, group)
        group["planned"] += 1
        group["attempts"] += job.get("attempts", 0)
        group["capped"] += job["key"] in capped
        if job["status"] in ("ok", "empty"):
            group["completed"] += 1
            group["empty"] += job["status"] == "empty"
            group["cached"] += bool(job.get("cached"))
        elif job.get("reason") == "no_more":
            group["exhausted"] += 1
        else:
            group["unresolved"] += 1
    if not groups:
        return None
    # Execution order spreads a small budget over the calendar. Present a
    # stable chronological list even when the actual requests are interleaved.
    def calendar_key(group):
        batch = group.get("batch", "")
        return (
            batches[batch], group["since"], group["until"],
            providers[batch, group["source"]],
        )

    ordered = sorted(groups.values(), key=calendar_key)
    for number, group in enumerate(ordered, 1):
        group["id"] = "D" + str(number)
    for job, group in by_task.values():
        job["window_id"] = group["id"]
    broad_tasks = {job["key"] for job in jobs if not job.get("window")}
    # Reading a new URL or attaching another passage later is not a discovery
    # by an unfiltered search. Only original search jobs enter the baseline.
    seen, samples = _baseline(hits, broad_tasks)
    plain = set(seen)
    dated = set()
    records = defaultdict(list)
    for hit in hits:
        entry = by_task.get(hit.get("task"))
        if not entry:
            continue
        task, _ = entry
        if task.get("batch") != hit.get("batch") or task["source"] != hit["source"]:
            raise ValueError("inconsistent date search observation")
        win = task["window"]
        hit["window"] = win
        hit["window_id"] = task["window_id"]
        hit["window_match"] = _check(win, hit)
        _compare(hit, seen, samples)
        dated.add(hit["result_id"])
        records[task["window_id"]].append(hit)
    for group in groups.values():
        matching = records[group["id"]]
        urls = {h["result_id"] for h in matching}
        group.update(
            hits=len(matching), urls=len(urls), additional_urls=len(urls - plain),
            **_changes(matching),
            returned_dates=dict(Counter(h["window_match"] for h in matching)),
        )
        if not group["completed"]:
            group["status"] = "unchecked"
        elif group["unresolved"] or group["capped"]:
            group["status"] = "partial"
        else:
            group["status"] = "results" if matching else "empty"
    return {
        "total": len(groups),
        "status": dict(Counter(g["status"] for g in groups.values())),
        "urls": len(dated), "baseline_urls": len(plain), "additional_urls": len(dated - plain),
        **_changes([h for group in records.values() for h in group]),
        "returned_dates": dict(Counter(h["window_match"] for rows in records.values() for h in rows)),
        "windows": ordered, "boundary": BOUNDARY,
    }


def compact(report):
    return {key: value for key, value in report.items() if key != "windows"}


def window_page(audit, offset=0, limit=30):
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("use a nonnegative offset and a limit in 1..100")
    data = audit.get("date_search") or {
        "total": 0, "status": {}, "urls": 0, "baseline_urls": 0, "additional_urls": 0,
        "updated_urls": 0, "changes": {}, "returned_dates": {},
        "windows": [], "boundary": BOUNDARY,
    }
    return {
        **compact(data), "offset": offset, "windows": data["windows"][offset:offset + limit],
        "next_offset": offset + limit if offset + limit < data["total"] else None,
    }
