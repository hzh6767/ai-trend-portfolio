"""Rebuild publisher-list references and track whether a destination was actually read."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from .model import term_key
from .urls import allowed_path, safe_url

PUBLISHER_GROUPS = ("additional", "feed_only", "headline_only", "both", "known")
CLASSIFICATIONS = (
    "candidate", "navigation", "off_host", "query", "same_page", "other_format",
    "http", "unusable", "over_limit",
)
READ_STATES = ("pending", "deferred", "read", "shared_page", "no_matching_text", "other_terms", "error")
TERM_CHECKS = ("quoted", "outside_quotes", "no_match", "unchecked")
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


def _read_key(url):
    return allowed_path(url, {urlsplit(url).hostname})


def _checks(records):
    """Reconcile successful term checks across reads of the same request path."""
    searches = defaultdict(dict)
    for record in records:
        if record["status"] not in ("read", "no_matching_text"):
            continue
        outcomes = searches[_read_key(record["url"])]
        found = {term_key(t) for t in record.get("matched_terms", [])}
        outside = {term_key(t) for t in record.get("unquoted_terms", [])}
        if record["status"] == "read" and "matched_terms" not in record:
            continue
        for term in record.get("terms", []):
            key = term_key(term)
            if key in found:
                if key not in outside:
                    outcomes[key] = "quoted"
                elif outcomes.get(key) != "quoted":
                    outcomes[key] = "outside_quotes"
            else:
                outcomes.setdefault(key, "no_match")
    return searches


def _validate(log, ref, seen):
    if (
        ref in seen or not re.fullmatch(r"H[1-9][0-9]*", log["id"])
        or not log["url"] or _read_key(log["url"]) != log["url"]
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
    excerpts, direct = defaultdict(list), defaultdict(list)
    for h in hits:
        if "headline" in h:
            origin = h["headline"]
            key = reference(h, origin["id"]), origin["entry"]
            if key in indexed:
                raise ValueError("duplicate headline observation")
            indexed[key] = h
        elif h["kind"] == "page_excerpt":
            excerpts[_read_key(h["url"])].append(h)
            direct[h["result_id"]].append(h)
        else:
            baseline.add(h["result_id"])

    blocked = {
        urlsplit(r["url"]).hostname
        for field in ("reads", "feeds", "publisher_checks", "headlines")
        for r in metadata.get(field, []) if r.get("host_stopped")
    }
    reads = {_read_key(r["url"]): r["status"] for r in metadata.get("reads", [])}
    searched = _checks(metadata.get("reads", []))
    seen, urls, added, reviewed = set(), set(), set(), set()
    untested = set()
    pending, deferred, shared = set(), set(), set()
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
            if excerpts.get(target):
                # Different fragments can point to a single request path. Keep each
                # URL's observations distinct even when a page was fetched once.
                if rid in direct:
                    state, passages = "read", direct[rid]
                    reviewed.add(rid)
                else:
                    state = "shared_page"
                    passages = direct[excerpts[target][0]["result_id"]]
                    shared.add(rid)
                row.update(excerpt_count=len(passages), first_excerpt=passages[0]["id"])
                if state == "shared_page":
                    row["excerpt_url"] = passages[0]["url"]
            else:
                state = reads.get(target, "deferred" if host in blocked else "pending")
                if state not in READ_STATES or state in ("read", "shared_page"):
                    raise ValueError("inconsistent headline reading status")
                if state == "pending":
                    pending.add(target)
                elif state == "deferred":
                    deferred.add(target)
            if target in searched:
                checks = {}
                for term in row["matched"]:
                    outcome = searched[target].get(term_key(term), "unchecked")
                    checks.setdefault(outcome, []).append(term)
                row["term_checks"] = checks
                if "unchecked" in checks:
                    untested.add(target)
                    if state == "no_matching_text" and len(checks) == 1:
                        state = "other_terms"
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
        "with_excerpts": len(reviewed), "with_shared_page": len(shared),
        "pages_with_unchecked_terms": len(untested),
        "pending_pages": len(pending), "deferred_pages": len(deferred),
        "boundary": (
            "A link label is a lead, not a passage from its destination. Additional URLs are compared "
            "with all non-headline observations except page reads. A shared page was checked under another "
            "URL for the same path. A page excerpt does not verify a particular fragment."
        ),
    }


def item_page(doc, headline="", status="", *, offset=0, limit=30):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("use a nonnegative offset and a limit of 1–100")
    logs = doc.audit.get("headlines", [])
    ref, rank = select(logs, headline)
    if status and status not in FILTERS:
        raise ValueError("unknown headline filter")
    total = 0
    rows = []
    for log in logs:
        if ref and log["ref"] != ref:
            continue
        for row in log["items"]:
            if rank and row["rank"] != rank:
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


def publisher_coverage(hits, results):
    """Measure the union against the same non-publisher baseline, even after articles are read."""
    counts = Counter()
    for result in results:
        records = [hits[i - 1] for i in result["hits"]]
        feeds = any("feed" in h for h in records)
        headlines = any("headline" in h for h in records)
        pages = any(h["kind"] == "page_excerpt" for h in records)
        baseline = any(h["kind"] != "page_excerpt" and "feed" not in h and "headline" not in h for h in records)
        if baseline:
            counts["baseline_urls"] += 1
        if not feeds and not headlines:
            continue
        group = "known" if baseline else "both" if feeds and headlines else "feed_only" if feeds else "headline_only"
        result["publisher_group"] = group
        counts[group] += 1
        if not baseline and pages:
            counts["additional_with_excerpt"] += 1
        if not baseline and not feeds and not pages:
            counts["additional_link_only"] += 1
    return {
        "baseline_urls": counts["baseline_urls"], "combined_urls": len(results),
        "additional_urls": counts["both"] + counts["feed_only"] + counts["headline_only"],
        **{k: counts[k] for k in ("both", "feed_only", "headline_only", "known",
                                 "additional_with_excerpt", "additional_link_only")},
        "boundary": (
            "Compare the union of feed and headline URLs with other sources in this report. "
            "Reading an article updates the excerpt count without changing its discovery group."
        ),
    }
