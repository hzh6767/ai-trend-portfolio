"""Measure what native date searches add to a verified report, offline."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wide_web_search.batches import evidence  # noqa: E402
from wide_web_search.details import content, phrase  # noqa: E402
from wide_web_search.exchange import load  # noqa: E402


def _urls(rows, status=None):
    return {
        h["result_id"] for h in rows
        if not status or h.get("original_time_match", h["time_match"]) == status
    }


def _counts(rows, jobs, capped, unresolved, named):
    keys = {j["key"] for j in jobs}
    inside = _urls(rows, "inside")
    matches = [h for h in rows if h["id"] in named]
    return {
        "planned": len(jobs),
        "last_run_attempts": sum(j.get("attempts", 0) for j in jobs),
        "completed": sum(j["status"] in ("ok", "empty") for j in jobs),
        "cached": sum(bool(j.get("cached")) for j in jobs),
        "capped": len(keys & capped),
        "unresolved": len(keys & unresolved),
        "observations": len(rows),
        "urls": len(_urls(rows)),
        "with_inside_date": len(inside),
        "with_name_in_text": len(_urls(matches)),
        "with_inside_date_and_name": len(_urls(matches, "inside")),
        "with_inside_and_outside": len(inside & _urls(rows, "outside")),
    }


def _compare(jobs, rows, capped, unresolved, named):
    dates = {j["key"] for j in jobs if j.get("window")}
    ordinary = [h for h in rows if h["task"] not in dates]
    extra = [h for h in rows if h["task"] in dates]
    versions = defaultdict(set)
    for item in ordinary:
        versions[item["result_id"]].add(evidence(item))
    changed = {
        h["result_id"] for h in extra
        if h["result_id"] in versions and evidence(h) not in versions[h["result_id"]]
    }
    return {
        "ordinary": _counts(ordinary, [j for j in jobs if j["key"] not in dates], capped, unresolved, named),
        "native": _counts(extra, [j for j in jobs if j["key"] in dates], capped, unresolved, named),
        "union": _counts(rows, jobs, capped, unresolved, named),
        "additional_urls": len(_urls(extra) - _urls(ordinary)),
        "known_urls_with_different_records": len(changed),
        "additional_with_inside_date": len(_urls(extra, "inside") - _urls(ordinary, "inside")),
    }


def measure(doc):
    """Compare the same observations twice. No reranking or network requests."""
    audit = doc.audit
    if not audit.get("date_search"):
        raise ValueError("choose a report containing native date searches")
    if audit.get("mixed_dates"):
        raise ValueError("different date ranges. Evaluate original searches separately")
    jobs = audit["jobs"]
    names = {j["key"]: j["source"] for j in jobs}
    rows = [h for h in doc.hits if h.get("task") in names]
    capped = set(audit["capped_jobs"])
    unresolved = set(audit["unresolved_jobs"])
    settings = {b["id"]: b["settings"] for b in audit.get("batches", []) if b["kind"] == "search"}
    patterns = {
        key: [phrase(q) for q in (cfg["topic"], *cfg["aliases"])]
        for key, cfg in (settings or {"": audit["settings"]}).items()
    }
    named = {
        h["id"] for h in rows
        if any(p.search(part) for part in content(h) for p in patterns[h.get("batch", "")])
    }
    total = _compare(jobs, rows, capped, unresolved, named)
    expected = audit["date_search"]
    if (
        total["additional_urls"] != expected["additional_urls"]
        or total["known_urls_with_different_records"] != expected["updated_urls"]
        or total["ordinary"]["urls"] != expected["baseline_urls"]
        or total["native"]["urls"] != expected["urls"]
    ):
        raise ValueError("date search totals disagree with the observations")
    return {
        "since": audit["settings"]["since"], "until": audit["settings"]["until"],
        "overall": total,
        "excluded_observations": len(doc.hits) - len(rows),
        "by_source": {
            source: _compare(
                [j for j in jobs if j["source"] == source],
                [h for h in rows if names[h["task"]] == source], capped, unresolved, named,
            )
            for source in dict.fromkeys(names.values())
        },
        "note": (
            "Counts use saved search observations only. Each source has its own baseline. "
            "Inside means at least one publication or first-publication date in range. "
            "Name counts check the topic or an explicit alias in the same observation's text. "
            "Neither global recall nor an equal-budget comparison is implied."
        ),
    }


def main():
    # Windows pipes may default to a legacy code page even in isolated mode.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        stats = measure(load(args.report, require_manifest=True))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return
    print("Scope               URLs    Date in range    Name in text    Both    Unresolved    Capped")
    for name in ("ordinary", "native", "union"):
        row = stats["overall"][name]
        print(f"{name:<15}{row['urls']:>9}{row['with_inside_date']:>17}"
              f"{row['with_name_in_text']:>16}{row['with_inside_date_and_name']:>8}"
              f"{row['unresolved']:>14}{row['capped']:>10}")
    delta = stats["overall"]
    print(
        f"Additional URLs {delta['additional_urls']} · "
        f"Known URLs with different records {delta['known_urls_with_different_records']} · "
        f"Additional URLs with an in-range date {delta['additional_with_inside_date']}"
    )
    print(stats["note"])


if __name__ == "__main__":
    main()
