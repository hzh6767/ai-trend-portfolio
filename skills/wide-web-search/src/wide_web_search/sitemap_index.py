"""Validate and rebuild references to saved sitemap positions, checks and work remaining."""

from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urlsplit

from .headline_index import reference
from .link_reads import (
    READ_STATES,
    TERM_CHECKS,
    LinkReads,
    match_term,
    matches_term,
    position_counts,
    stopped_hosts,
)
from .sitemap_queue import key, pending
from .urls import allowed_map, allowed_path, safe_url

STATUSES = ("candidate", "over_limit", "off_host", "query", "http", "other_format", "same_page")
CHILD_STATES = ("offline", "map_pending", "map_checked", "map_error", "map_deferred")
FILTERS = (*STATUSES, "child", *CHILD_STATES, *READ_STATES, "additional", "known", *TERM_CHECKS)
OFFLINE = ("file", "snapshot")


def _validate(log, ref, seen):
    url = log["url"]
    address = safe_url(url)
    host = urlsplit(address).hostname
    entries, examined = log.get("entries", 0), log.get("examined", 0)
    index = log.get("format") == "sitemapindex"
    if (
        not address or allowed_map(url, {host}) != url or ref in seen
        or not re.fullmatch(r"M[1-9][0-9]*", log["id"])
        or log["status"] not in ("checked", "empty", "error")
        or log["input"] not in (*OFFLINE, "url", "child", "declared")
        or not 0 <= examined <= entries <= 50000
        or (log["status"] == "checked") != bool(entries)
        or log.get("matches", 0) != len(log["items"]) + log.get("remaining", 0)
        or not 0 <= log.get("matches", 0) <= examined
        or entries != examined + sum(log.get("skipped", {}).values())
        or (examined if index else 0) != len(log["children"]) + sum(log.get("omitted_children", {}).values())
        or (index and log["items"])
        or log.get("remaining", 0) != sum(log.get("omitted_matches", {}).values())
        or (log["status"] != "error" and not re.fullmatch(r"[0-9a-f]{64}", log.get("sha256", "")))
        or (log.get("parent") and allowed_map(log["parent"], {host}) != log["parent"])
    ):
        raise ValueError("inconsistent sitemap audit")
    seen.add(ref)


def _validate_check(check):
    address = safe_url(check["url"])
    host = urlsplit(address).hostname
    if (
        not host or check["url"] != "https://" + host + "/robots.txt"
        or check["status"] not in ("declared", "none", "error")
        or bool(check["roots"]) != (check["status"] == "declared")
        or any(not u or allowed_map(u, {host}) != u for u in check["roots"])
        or check["declared"] != len(check["roots"]) + check["remaining"] + check["duplicates"] + check["withheld"]
    ):
        raise ValueError("inconsistent sitemap declaration")


def select(logs, value):
    if not value:
        return "", None
    ref, sep, position = value.strip().upper().partition("#")
    ref = ref.rstrip()
    log = next((row for row in logs if row["ref"] == ref), None)
    if not log:
        raise ValueError("unknown sitemap. See sitemap-items for this report")
    if not sep:
        return ref, None
    if not re.fullmatch(r"[1-9][0-9]{0,7}", position) or not any(
        row["rank"] == int(position) for row in (log["items"] or log["children"])
    ):
        raise ValueError("unknown sitemap position. Choose a saved position such as M1#3")
    return ref, int(position)


def _child_status(log, row, checked, reading):
    url = row["url"]
    target = checked.get(key(url, log["terms"]))
    if log["input"] in OFFLINE:
        return "offline"
    if not target:
        return "map_deferred" if urlsplit(url).hostname in reading.blocked else "map_pending"
    row["map_ref"] = reference(target, target["id"])
    return "map_error" if target["status"] == "error" else "map_checked"


def _children(log, checked, reading):
    host = urlsplit(log["url"]).hostname
    last = 0
    rows = []
    for original in log["children"]:
        row = dict(original)
        row.pop("map_ref", None)
        row.pop("map_status", None)
        rank, url, status = row["rank"], row["url"], row["status"]
        if (
            type(rank) is not int or not last < rank <= log["entries"]
            or status not in ("child", "off_host", "http", "query", "same_page", "other_format")
            or (url and not safe_url(url))
            or (status == "child" and (not url or allowed_map(url, {host}) != url))
        ):
            raise ValueError("inconsistent child sitemap")
        last = rank
        if status == "child":
            row["map_status"] = _child_status(log, row, checked, reading)
        rows.append(row)
    log["children"] = rows


def _check_hit(hit, log, row):
    if not hit:
        raise ValueError("missing sitemap observation")
    origin = hit["sitemap"]
    target = allowed_path(row["url"], {urlsplit(log["url"]).hostname})
    if (
        not target or hit["kind"] != "outbound_link" or hit["category"] != "sitemap"
        or hit["source"] != "publisher/sitemap" or hit["rank"] != row["rank"]
        or hit["url"] != row["url"] or hit["via"] != log["url"]
        or hit["title"] != row["title"] or hit.get("quote") or hit.get("snippet")
        or hit.get("published") != row.get("news_published", "")[:10]
        or hit.get("date_kind") != ("published" if "news_published" in row else "")
        or origin["sha256"] != log["sha256"]
        or any(origin.get(k) != row.get(k) for k in (
            "field", "terms", "lastmod", "lastmod_local", "news_published", "news_published_local",
        ))
    ):
        raise ValueError("inconsistent sitemap observation")
    return target


def coverage(metadata, hits):
    logs = metadata.get("sitemaps", [])
    checks = metadata.get("sitemap_checks", [])
    if not checks and not logs and not any("sitemap" in h for h in hits):
        return None
    for check in checks:
        _validate_check(check)
    indexed, prior = {}, set()
    for hit in hits:
        if "sitemap" in hit:
            origin = hit["sitemap"]
            address = (reference(hit, origin["id"]), origin["entry"])
            if address in indexed:
                raise ValueError("duplicate sitemap observation")
            indexed[address] = hit
        elif hit["kind"] != "page_excerpt":
            prior.add(hit["result_id"])
    reading = LinkReads(metadata, hits)
    seen = set()
    checked = {}
    for log in logs:
        ref = reference(log, log["id"])
        _validate(log, ref, seen)
        log["ref"] = ref
        if log["input"] not in OFFLINE:
            checked[key(log["url"], log["terms"])] = log
    urls = set()
    counts, child_counts = Counter(), Counter()
    for log in logs:
        _children(log, checked, reading)
        child_counts.update(r.get("map_status", r["status"]) for r in log["children"])
        local = set()
        items = [dict(row) for row in log["items"]]
        log["items"] = items
        last = 0
        for row in items:
            for field in ("hit_id", "result_id", "change", "read_status", "term_checks",
                          "excerpt_count", "first_excerpt", "excerpt_url"):
                row.pop(field, None)
            rank, url, status = row["rank"], row["url"], row["status"]
            if (
                type(rank) is not int or not last < rank <= log["entries"]
                or status not in STATUSES or (url and not safe_url(url))
                or not row["title"] or not row["matched"]
            ):
                raise ValueError("inconsistent sitemap position")
            last = rank
            if status != "candidate":
                continue
            hit = indexed.pop((log["ref"], rank), None)
            target = _check_hit(hit, log, row)
            rid = hit["result_id"]
            local.add(rid)
            state = reading.annotate(row, rid, target)
            change = "known" if rid in prior else "additional"
            row.update(hit_id=hit["id"], result_id=rid, read_status=state, change=change)
            hit["sitemap"] = {**hit["sitemap"], "ref": log["ref"], "read_status": state, "change": change}
        available = log.get("candidate_urls", 0)
        if not len(local) <= available <= log.get("matches", 0):
            raise ValueError("inconsistent unique sitemap URL count")
        urls.update(local)
        log.update(
            urls=len(local), additional_urls=len(local - prior), unindexed_urls=available - len(local),
            counts=dict(Counter(row["status"] for row in items)),
            outside_previews=sum(bool(r["not_shown"]) for r in items),
            offline_children=sum(r.get("map_status") == "offline" for r in log["children"]),
        )
        log["term_counts"] = position_counts(log)
        counts.update(log["counts"])
    if indexed:
        raise ValueError("missing sitemap audit")
    remaining = Counter(urlsplit(u).hostname for u, *_ in pending(metadata))
    return {
        "files": len(logs), "checks": len(checks),
        "empty": sum(r["status"] == "empty" for r in logs),
        "errors": sum(r["status"] == "error" for r in [*logs, *checks]),
        "no_declarations": sum(not r["declared"] and r["status"] == "none" for r in checks),
        "withheld": sum(r["withheld"] for r in checks),
        "pending_maps": sum(n for h, n in remaining.items() if h not in reading.blocked),
        "deferred_maps": sum(n for h, n in remaining.items() if h in reading.blocked),
        "remaining_by_host": dict(remaining),
        "child_counts": dict(child_counts),
        "omitted_children": sum(sum(r.get("omitted_children", {}).values()) for r in logs)
        + sum(c["remaining"] for c in checks),
        "skipped": sum(sum(r.get("skipped", {}).values()) for r in logs),
        "warnings": sum(sum(r.get("warnings", {}).values()) for r in logs),
        **{k: sum(r.get(k, 0) for r in logs) for k in (
            "entries", "examined", "matches", "remaining", "outside_previews", "offline_children",
        )},
        "counts": dict(counts), "urls": len(urls), "additional_urls": len(urls - prior),
        "files_with_unindexed_urls": sum(r["unindexed_urls"] > 0 for r in logs),
        **reading.summary(),
        "boundary": (
            "Sitemaps are publisher lists. URL words and metadata only identify leads. "
            "Last modification times can differ from publication dates. Child maps and pages "
            "are counted separately. A list may be incomplete, stale or absent."
        ),
    }


def compact_checks(checks):
    return [
        {**{k: v for k, v in row.items() if k != "roots"}, "retained": len(row["roots"])}
        for row in checks
    ]


def item_page(doc, sitemap="", status="", *, offset=0, limit=30, queue=False, matched_term=""):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("use a nonnegative offset and a limit of 1–100")
    logs = doc.audit.get("sitemaps", [])
    ref, rank = select(logs, sitemap)
    term = match_term(logs, ref, matched_term)
    if status and status not in FILTERS:
        raise ValueError("unknown sitemap filter")
    if queue:
        if sitemap or status or term:
            raise ValueError("the queue lists all unvisited maps. Omit sitemap, status and term filters")
        blocked = stopped_hosts(doc.audit)
        total, rows = 0, []
        for url, terms, excess, parent in pending(doc.audit):
            if offset <= total < offset + limit:
                deferred = urlsplit(url).hostname in blocked
                rows.append({
                    "url": url, "terms": terms, "omitted_terms": excess, "via": parent,
                    "map_status": "map_deferred" if deferred else "map_pending",
                })
            total += 1
        return {
            "coverage": doc.audit.get("sitemap_coverage"), "queue": True,
            "total": total, "offset": offset, "items": rows,
            "next_offset": offset + limit if offset + limit < total else None,
        }
    total = 0
    rows = []
    for log in logs:
        if ref and log["ref"] != ref:
            continue
        for row in log["items"] or log["children"]:
            if (rank and row["rank"] != rank) or not matches_term(row, term):
                continue
            if status and status not in (
                row["status"], row.get("map_status"), row.get("change"), row.get("read_status"),
                *row.get("term_checks", {}),
            ):
                continue
            if offset <= total < offset + limit:
                rows.append({**row, "sitemap": log["ref"], "via": log["url"]})
            total += 1
    return {
        "checks": compact_checks(doc.audit.get("sitemap_checks", [])),
        "files": [{k: v for k, v in log.items() if k not in ("items", "children")} for log in logs],
        "coverage": doc.audit.get("sitemap_coverage"),
        "total": total, "offset": offset, "items": rows,
        "next_offset": offset + limit if offset + limit < total else None,
    }
