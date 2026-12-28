"""Rebuild publisher-list references and track whether a destination was actually read."""

from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urlsplit

from .link_reads import (
    READ_STATES,
    TERM_CHECKS,
    LinkReads,
    match_term,
    matches_term,
    position_counts,
    read_key,
)
from .urls import allowed_path, safe_url

CHANNEL_GROUP = {
    (True, False, False): "feed_only", (False, True, False): "headline_only",
    (True, True, False): "both", (False, False, True): "sitemap_only",
    (True, False, True): "feed_sitemap", (False, True, True): "headline_sitemap",
    (True, True, True): "all_three",
}
PUBLISHER_GROUPS = ("additional", *CHANNEL_GROUP.values(), "known")
CLASSIFICATIONS = (
    "candidate", "navigation", "off_host", "query", "same_page", "other_format",
    "http", "unusable", "over_limit",
)
FILTERS = (*CLASSIFICATIONS, *READ_STATES, "additional", "known", *TERM_CHECKS)


def reference(row, label):
    return f"{row['batch']}/{label}" if row.get("batch") else label


def select(logs, value):
    """Resolve an exact page or anchor number. Positions are sparse in the saved list."""
    if not value:
        return "", None
    ref, sep, pos = value.strip().upper().partition("#")
    ref = ref.rstrip()
    log = next((x for x in logs if x["ref"] == ref), None)
    if not log:
        raise ValueError("unknown headline list. See headline-items for this report")
    if not sep:
        return ref, None
    if not re.fullmatch(r"[1-9][0-9]{0,7}", pos) or not any(i["rank"] == int(pos) for i in log["items"]):
        raise ValueError("unknown headline position. Choose a saved link such as H1#3")
    return ref, int(pos)


def _validate(log, ref, seen):
    if (
        ref in seen or not re.fullmatch(r"H[1-9][0-9]*", log["id"])
        or not log["url"] or read_key(log["url"]) != log["url"]
        or log["status"] not in ("checked", "empty", "error")
        or log.get("matches", 0) != len(log["items"]) + log.get("remaining", 0)
        or log.get("anchors", 0) != log.get("examined", 0) + sum(log.get("skipped", {}).values())
        or sum(log.get("omitted_matches", {}).values()) != log.get("remaining", 0)
        or not 0 <= log.get("matches", 0) <= log.get("examined", 0)
        or (log["status"] == "checked") != bool(log.get("matches", 0))
    ):
        raise ValueError("inconsistent headline list")
    seen.add(ref)


def coverage(metadata, hits):
    logs = metadata.get("headlines", [])
    if not logs and not any("headline" in h for h in hits):
        return None
    indexed, baseline = {}, set()
    reading = LinkReads(metadata, hits)
    for h in hits:
        if "headline" in h:
            origin = h["headline"]
            key = reference(h, origin["id"]), origin["entry"]
            if key in indexed:
                raise ValueError("duplicate headline observation")
            indexed[key] = h
        elif h["kind"] != "page_excerpt":
            baseline.add(h["result_id"])

    seen, urls, added = set(), set(), set()
    all_states = Counter()
    for log in logs:
        ref = reference(log, log["id"])
        _validate(log, ref, seen)
        log["ref"] = ref
        items = [dict(row) for row in log["items"]]
        log["items"] = items
        last_rank = 0
        local = set()
        for row in items:
            for key in ("hit_id", "result_id", "change", "read_status", "term_checks",
                        "excerpt_count", "first_excerpt", "excerpt_url"):
                row.pop(key, None)
            status, rank, url = row["status"], row["rank"], row["url"]
            if (
                type(rank) is not int or not last_rank < rank <= log["anchors"]
                or status not in CLASSIFICATIONS or (url and not safe_url(url))
                or not row["title"] or not row["matched"]
            ):
                raise ValueError("inconsistent headline position or link")
            last_rank = rank
            if status != "candidate":
                continue
            hit = indexed.pop((ref, rank), None)
            host = urlsplit(log["url"]).hostname
            target = allowed_path(url, {host})
            if (
                not target or not hit or hit["kind"] != "outbound_link"
                or hit["source"] != "publisher/links" or hit["category"] != "headline"
                or hit["rank"] != rank or hit["url"] != url or hit["via"] != log["url"]
                or hit["title"] != row["title"] or hit.get("quote") or hit.get("snippet")
                or hit["headline"]["sha256"] != log["sha256"]
                or hit["headline"]["field"] != row["field"] or row["region"] != "body"
            ):
                raise ValueError("inconsistent headline observation")
            rid = hit["result_id"]
            local.add(rid)
            urls.add(rid)
            if rid not in baseline:
                added.add(rid)
            state = reading.annotate(row, rid, target)
            change = "additional" if rid not in baseline else "known"
            row.update(hit_id=hit["id"], result_id=rid, read_status=state, change=change)
            hit["headline"] = {**hit["headline"], "ref": ref, "read_status": state, "change": change}
        available = log.get("candidate_urls", len(local))
        if not len(local) <= available <= log.get("matches", 0):
            raise ValueError("inconsistent candidate URL count")
        log.update(
            unindexed_urls=available - len(local),
            urls=len(local), additional_urls=len(local - baseline),
            counts=dict(Counter(r["status"] for r in items)),
            extra_labels=sum(bool(r.get("other_labels")) for r in items),
            outside_previews=sum(bool(r["not_shown"]) for r in items),
        )
        log["term_counts"] = position_counts(log)
        all_states.update(log["counts"])
    if indexed:
        raise ValueError("missing headline audit")
    return {
        "pages": len(logs), "errors": sum(log["status"] == "error" for log in logs),
        **{k: sum(log.get(k, 0) for log in logs) for k in (
            "anchors", "examined", "matches", "remaining", "extra_labels", "outside_previews",
        )},
        "pages_with_unindexed_urls": sum(log["unindexed_urls"] > 0 for log in logs),
        "counts": dict(all_states), "urls": len(urls), "additional_urls": len(added),
        **reading.summary(),
        "boundary": (
            "A link label is a lead, not a passage from its destination. Additional URLs are compared "
            "with all non-headline observations except page reads. A shared page was checked under another "
            "URL for the same path. A page excerpt does not verify a particular fragment."
        ),
    }


def item_page(doc, headline="", status="", *, offset=0, limit=30, matched_term=""):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("use a nonnegative offset and a limit of 1–100")
    logs = doc.audit.get("headlines", [])
    ref, rank = select(logs, headline)
    term = match_term(logs, ref, matched_term)
    if status and status not in FILTERS:
        raise ValueError("unknown headline filter")
    total = 0
    rows = []
    for log in logs:
        if ref and log["ref"] != ref:
            continue
        for row in log["items"]:
            if (rank and row["rank"] != rank) or not matches_term(row, term):
                continue
            if status and status not in (
                row["status"], row.get("change"), row.get("read_status"), *row.get("term_checks", {}),
            ):
                continue
            if offset <= total < offset + limit:
                rows.append({**row, "headline": log["ref"], "via": log["url"]})
            total += 1
    return {
        "pages": [{k: v for k, v in log.items() if k != "items"} for log in logs],
        "coverage": doc.audit.get("headline_coverage"),
        "total": total, "offset": offset, "items": rows,
        "next_offset": offset + limit if offset + limit < total else None,
    }


def publisher_coverage(hits, results, *, maps=False):
    """Measure the union against the same non-publisher baseline, even after articles are read."""
    counts = Counter()
    for result in results:
        records = [hits[i - 1] for i in result["hits"]]
        feeds = any("feed" in h for h in records)
        headlines = any("headline" in h for h in records)
        sitemaps = any("sitemap" in h for h in records)
        pages = any(h["kind"] == "page_excerpt" for h in records)
        baseline = any(h["kind"] != "page_excerpt" and not any(
            k in h for k in ("feed", "headline", "sitemap")
        ) for h in records)
        if baseline:
            counts["baseline_urls"] += 1
        if not feeds and not headlines and not sitemaps:
            continue
        group = "known" if baseline else CHANNEL_GROUP[feeds, headlines, sitemaps]
        result["publisher_group"] = group
        counts[group] += 1
        if not baseline:
            if pages:
                counts["additional_with_excerpt"] += 1
            elif not feeds:
                counts["additional_link_only"] += 1
            elif any(h.get("snippet") for h in records):
                counts["additional_with_summary"] += 1
            else:
                counts["additional_title_only"] += 1
    return {
        "baseline_urls": counts["baseline_urls"], "combined_urls": len(results),
        "additional_urls": sum(counts[name] for name in CHANNEL_GROUP.values()),
        **({name: counts[name] for channels, name in CHANNEL_GROUP.items() if channels[2]} if maps else {}),
        **{k: counts[k] for k in ("both", "feed_only", "headline_only", "known",
                                 "additional_with_excerpt", "additional_link_only",
                                 "additional_with_summary", "additional_title_only")},
        "boundary": (
            "Compare the union of publisher URLs with other sources in this report. "
            "Reading an article updates the excerpt count without changing its discovery group."
        ),
    }
