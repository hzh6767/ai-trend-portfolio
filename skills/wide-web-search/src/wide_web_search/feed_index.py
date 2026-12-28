"""Rebuild feed addresses and comparisons after a report is combined or extended."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from .batches import contribution, evidence, feed_selection
from .model import term_key
from .urls import safe_url

STATES = ("matched", "kept_unmatched", "no_match", "related_only", "no_text", "no_url", "over_limit")


FILTERS = {
    "unretained": lambda item: item["matched"] and not item["hit_ids"],
    "partial_text": lambda item: item.get("partial_text"),
    "unread_content": lambda item: item.get("unread_content"),
    "withheld": lambda item: item.get("withheld"),
    "related": lambda item: item.get("related"),
}
ITEM_FILTERS = (*STATES, *FILTERS)


def reference(row, label):
    return f"{row['batch']}/{label}" if row.get("batch") else label


def reconcile(checks, logs):
    """Retain discovery choices, but remove later attempts from the open queue."""
    if not checks:
        return []
    attempted = {
        (row["url"], tuple(map(term_key, row["terms"])))
        for row in logs if row.get("url") and row.get("terms")
    }
    rows = []
    for check in checks:
        # Historical discoveries have no search terms to compare.
        if not check.get("terms"):
            rows.append(check)
            continue
        terms = tuple(map(term_key, check["terms"]))
        supplied = set(check["selected"] + check["already_supplied"])
        remaining = [u for u in check["candidates"] if u not in supplied]
        rows.append({
            **check,
            "pending": [u for u in remaining if (u, terms) not in attempted],
            "continued": [u for u in remaining if (u, terms) in attempted],
        })
    return rows


def coverage(logs, hits):
    """Compare every feed item with the non-feed evidence in the entire report."""
    baseline = defaultdict(set)
    by_feed = defaultdict(list)
    for h in hits:
        if h["kind"] == "feed_entry":
            by_feed[reference(h, h["feed"]["id"])].append(h)
        else:
            baseline[h["result_id"]].add(evidence(h))
    if not logs and not by_feed:
        return None

    all_urls, added, updated = set(), set(), set()
    seen = set()
    for log in logs:
        ref = reference(log, log["id"])
        if not re.fullmatch(r"F[1-9][0-9]*", log["id"]) or ref in seen:
            raise ValueError("invalid or repeated feed address")
        if log.get("url") and not safe_url(log["url"]):
            raise ValueError("invalid feed address")
        seen.add(ref)
        log["ref"] = ref
        items = [dict(row, hit_ids=[]) for row in log["items"]]
        log["items"] = items
        group = by_feed.pop(ref, [])
        ids, fresh, changed = set(), set(), set()
        for h in group:
            origin = h["feed"]
            rank = origin["entry"]
            if type(rank) is not int or not 1 <= rank <= len(items):
                raise ValueError("invalid feed position")
            row = items[rank - 1]
            if (
                origin["sha256"] != log.get("sha256") or origin["url"] != log.get("url")
                or row["url"] != h["url"] or h["rank"] != rank
                or h["source"] != "feed/" + log["format"] or h["category"] != "feed"
            ):
                raise ValueError("inconsistent feed source or position")
            key = h["result_id"]
            change = contribution(baseline, key, evidence(h))
            h["feed"] = {**origin, "ref": ref, "change": change}
            row["hit_ids"].append(h["id"])
            ids.add(key)
            if change == "new_url":
                fresh.add(key)
            elif change == "new_evidence":
                changed.add(key)

        for i, item in enumerate(items, 1):
            if (
                item["rank"] != i or item["status"] not in STATES
                or (item["url"] and not safe_url(item["url"]))
                or any(r["url"] and not safe_url(r["url"]) for r in item.get("related", []))
                or len(item["hit_ids"]) != item["observations"]
                or bool(item["hit_ids"]) != (item["status"] in ("matched", "kept_unmatched"))
            ):
                raise ValueError("inconsistent feed entry")
        counts = Counter(item["status"] for item in items)
        if (
            log["status"] not in ("checked", "empty", "error")
            or log.get("examined", 0) != len(items)
            or log.get("entries", 0) != len(items) + log.get("remaining", 0)
            or log.get("observations", 0) != len(group)
            or log.get("matched", 0) != counts["matched"]
            or log.get("kept", 0) != counts["matched"] + counts["kept_unmatched"]
            or log.get("counts", {}) != dict(counts)
        ):
            raise ValueError("inconsistent feed counts")
        log.update(
            urls=len(ids), additional_urls=len(fresh), updated_urls=len(changed),
            term_matches=sum(bool(item["matched"]) for item in items),
            unretained_matches=sum(bool(FILTERS["unretained"](item)) for item in items),
            partial_entries=sum(bool(item.get("partial_text")) for item in items),
            unread_entries=sum(bool(item.get("unread_content")) for item in items),
        )
        all_urls.update(ids)
        added.update(fresh)
        updated.update(changed)
    if by_feed:
        raise ValueError("missing feed audit")
    return {
        "inputs": len(logs), "errors": sum(log["status"] == "error" for log in logs),
        "empty": sum(log["status"] == "empty" for log in logs),
        **{field: sum(log.get(field, 0) for log in logs)
           for field in ("entries", "examined", "remaining", "matched", "kept", "observations",
                         "related_entries", "omitted_related", "withheld_entries", "term_matches",
                         "unretained_matches", "partial_entries", "unread_entries")},
        "urls": len(all_urls), "additional_urls": len(added), "updated_urls": len(updated),
        "boundary": (
            "Each feed is a limited snapshot. URL changes compare with all non-feed records "
            "in this report. Different snippets or metadata can refer to the same article."
        ),
    }


def item_page(doc, feed="", status="", *, offset=0, limit=30):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("use a nonnegative offset and a limit of 1–100")
    logs = doc.audit.get("feeds", [])
    feed, entry = feed_selection(logs, feed)
    if status and status not in ITEM_FILTERS:
        raise ValueError("unknown feed entry status")
    accepts = FILTERS.get(status, lambda item: not status or item["status"] == status)
    total = 0
    rows = []
    for log in logs:
        if feed and log["ref"] != feed:
            continue
        for row in log["items"]:
            if entry and row["rank"] != entry:
                continue
            if not accepts(row):
                continue
            if offset <= total < offset + limit:
                rows.append({
                    **row, "feed": log["ref"],
                    "result_ids": sorted({doc.hits[i - 1]["result_id"] for i in row["hit_ids"]}),
                })
            total += 1
    return {
        "feeds": [{k: v for k, v in log.items() if k != "items"} for log in logs],
        "publishers": doc.audit.get("publisher_checks", []),
        "coverage": doc.audit.get("feed_coverage"),
        "total": total, "offset": offset, "items": rows,
        "next_offset": offset + limit if offset + limit < total else None,
    }
