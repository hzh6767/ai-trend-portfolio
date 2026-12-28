"""Rebuild PDF leads and match separate page receipts to their actual excerpts."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from urllib.parse import unquote, urlsplit

from .details import phrase
from .link_reads import stopped_hosts
from .model import short_id, term_key
from .pdf_occurrences import MAX_EXCERPTS, MAX_RECOVERY, check_occurrences, occurrence_coverage
from .urls import allowed_pdf, canonical

STATES = ("pending", "partial", "read", "no_match", "needs_text", "error", "deferred")
MAX_ORIGINS = 8


def address(url):
    """Group document fragments without granting authority to fetch the target."""
    if not isinstance(url, str) or ".pdf" not in url.lower():
        return ""
    link = canonical(url)
    host = urlsplit(link).hostname
    if not host or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", host):
        return ""
    return allowed_pdf(link, {host})


def label_terms(url, titles, patterns):
    """A label is a targeting hint, never evidence that the PDF contains a term."""
    path = term_key(unquote(urlsplit(url).path))
    fields = (path, path.replace("_", " "), *[term_key(s) for s in titles])
    return [t for t, pattern in patterns.items() if any(pattern.search(s) for s in fields)]


def leads(audit, hits):
    """Preserve origins that the HTML reader deliberately excludes."""
    for hit in hits:
        if hit.get("kind") == "pdf_excerpt":
            continue
        url = address(hit.get("url"))
        if url:
            yield url, {
                "source": hit["source"], "hit_id": hit["id"], "title": hit["title"],
                **({"batch": hit["batch"]} if hit.get("batch") else {}),
            }
    for field in ("headlines", "sitemaps", "reads"):
        for index, log in enumerate(audit.get(field, []), 1):
            known = set()
            for row in log.get("items", []):
                if row["status"] != "other_format":
                    continue
                url = address(row.get("url"))
                if url and urlsplit(url).hostname == urlsplit(log["url"]).hostname:
                    known.add(url)
                    yield url, {
                        "source": field, "ref": f"{log['ref']}#{row['rank']}",
                        "via": log["url"], "title": row["title"],
                    }
            for row in log.get("pdf_links", []):
                url = address(row.get("url"))
                if (
                    not url or url != row["url"] or urlsplit(url).hostname != urlsplit(log["url"]).hostname
                    or log["status"] not in ("checked", "empty", "read", "no_matching_text")
                    or type(row["rank"]) is not int or row["rank"] <= 0
                    or not isinstance(row["title"], str)
                ):
                    raise ValueError("invalid PDF link in publisher metadata")
                if url not in known:
                    ref = log.get("ref", f"article {index}")
                    yield url, {
                        "source": field, "ref": f"{ref}#{row['rank']}",
                        "via": log["url"], "title": row["title"],
                    }


def term_set(terms):
    return frozenset(term_key(t) for t in terms)


def locator(page, start, size):
    return f"PDF page {page} · extracted characters {start + 1}–{start + size}"


def _valid_page(page, log):
    return type(page) is int and log["first_page"] <= page <= log["last_page"]


def _check_receipt(log, quotes):
    """Do not let a stale receipt silently point to a different page or edition."""
    terms = log["terms"]
    cap = log.get("recovery_limit", MAX_EXCERPTS)
    if (
        type(cap) is not int or not 1 <= cap <= MAX_RECOVERY
        or ("recovery_limit" in log and "requested_occurrence" in log)
        or not isinstance(terms, list) or not 1 <= len(terms) <= 48
        or any(not isinstance(t, str) or not 1 <= len(t) <= 120 for t in terms)
        or len(term_set(terms)) != len(terms)
        or log["method"] not in ("publisher", "local_pdf", "local_text")
        or log["excerpts"] != len(quotes) or len(quotes) > cap
        or not log["url"] or address(log["url"]) != log["url"]
    ):
        raise ValueError("invalid PDF receipt")
    if log["status"] == "error":
        if quotes or not log.get("reason"):
            raise ValueError("inconsistent failed PDF read")
        return
    start, last, pages = (log[k] for k in ("first_page", "last_page", "pages"))
    if (
        not all(type(x) is int for x in (start, last, pages))
        or not 1 <= start <= last <= pages <= 100_000 or last - start >= 40
        or not re.fullmatch("[0-9a-f]{64}", log["sha256"])
    ):
        raise ValueError("invalid PDF page interval")
    matches = log["matches"]
    if not isinstance(matches, dict) or not set(matches).issubset(terms):
        raise ValueError("invalid PDF term references")
    for values in (log["blank_pages"], log["shortened_pages"], *matches.values()):
        if not isinstance(values, list) or not all(_valid_page(x, log) for x in values) or (
            values != sorted(set(values))
        ):
            raise ValueError("invalid recorded PDF page")
    blank = set(log["blank_pages"])
    if any(not v or blank.intersection(v) for v in matches.values()):
        raise ValueError("inconsistent PDF page matches")
    covered = set()
    for hit in quotes:
        pdf = hit["pdf"]
        page, quote, offset = hit["page"], hit["quote"], pdf["offset"]
        if (
            hit["url"] != log["url"] or hit["kind"] != "pdf_excerpt"
            or hit["source"] != "pdf" or hit["category"] != "document"
            or hit.get("via") or hit["snippet"] != quote or not 1 <= len(quote) <= 300
            or type(offset) is not int or offset < 0 or not _valid_page(page, log)
            or pdf["sha256"] != log["sha256"] or pdf["method"] != log["method"]
            or hit["locator"] != locator(page, offset, len(quote))
            or not pdf["terms"] or any(
                page not in matches.get(t, []) or not phrase(t).search(term_key(quote))
                for t in pdf["terms"]
            )
        ):
            raise ValueError("inconsistent PDF excerpt")
        covered.update(pdf["terms"])
        pdf["ref"] = log["ref"]
    check_occurrences(log, quotes)
    if log["unquoted_terms"] != [t for t in terms if t in matches and t not in covered]:
        raise ValueError("inconsistent PDF excerpt coverage")
    expected = "matched" if matches else "no_match"
    if len(blank) == last - start + 1:
        expected = "no_text"
    if log["status"] != expected:
        raise ValueError("inconsistent PDF status")


def _receipts(audit, hits):
    index = defaultdict(list)
    for hit in hits:
        if hit.get("kind") == "pdf_excerpt" or "pdf" in hit:
            index[hit.get("batch"), hit["pdf"]["key"]].append(hit)
    labels = {part["id"] for part in audit.get("batches", [])}
    counters, seen = Counter(), set()
    for log in audit.get("pdf_reads", []):
        batch = log.get("batch")
        key = batch, log["key"]
        if key in seen or (batch not in labels if labels else batch is not None):
            raise ValueError("invalid or duplicate PDF reference")
        seen.add(key)
        counters[batch] += 1
        log["ref"] = (batch + "/" if batch else "") + f"P{counters[batch]}"
        quotes = index.pop(key, [])
        _check_receipt(log, quotes)
        log["hit_ids"] = [q["id"] for q in quotes]
        yield log
    if index:
        raise ValueError("PDF excerpt has no corresponding page receipt")


def progress(logs, terms=None, *, digest="", method=""):
    """Never fill a missing page using another document version or term list."""
    same = term_set(terms) if terms is not None else None
    valid = [log for log in logs if log["status"] != "error"
             and (not method or log["method"] == method)]
    if not digest and valid:
        digest = valid[-1]["sha256"]
    edition = [log for log in valid if log["sha256"] == digest]
    # A focused recheck can contribute quotes, but it must not replace the
    # active page scan, or count intervening pages as fully searched.
    selected = [log for log in edition if "recovery_limit" not in log
                and (same is None or same == term_set(log["terms"]))]
    if same is None:
        selected = [log for log in selected if "requested_occurrence" not in log] or selected
    if not selected:
        return {"next_page": 1, "checked_pages": 0, "state": "pending"}
    latest = selected[-1]
    pages = latest["pages"]
    language = term_set(latest["terms"])
    selected = [log for log in selected if term_set(log["terms"]) == language]
    checked, blank, shortened, matched, quoted = set(), set(), set(), set(), set()
    for log in selected:
        if log["pages"] != pages:
            raise ValueError("inconsistent PDF page counts for the same bytes")
        checked.update(range(log["first_page"], log["last_page"] + 1))
        blank.update(log["blank_pages"])
        shortened.update(log["shortened_pages"])
        matched.update(term_set(log["matches"]))
        quoted.update(term_set(log["matches"]) - term_set(log["unquoted_terms"]))
    supplements = [log for log in edition if (
        "recovery_limit" in log or "requested_occurrence" in log
    ) and log not in selected]
    for log in supplements:
        quoted.update(term_set(log["matches"]) - term_set(log["unquoted_terms"]))
    next_page = next((n for n in range(1, len(checked) + 2) if n not in checked), None)
    if next_page > pages:
        next_page = None
    if next_page:
        state = "partial"
    elif blank or shortened:
        state = "needs_text"
    else:
        state = "read" if matched else "no_match"
    return {
        "state": state, "pages": pages, "checked_pages": len(checked), "next_page": next_page,
        "blank_pages": len(blank), "shortened_pages": len(shortened),
        "terms": latest["terms"], "sha256": digest, "method": latest["method"],
        "matched_terms": [t for t in latest["terms"] if term_key(t) in matched],
        "unquoted_terms": [t for t in latest["terms"] if term_key(t) in matched - quoted],
        "hit_ids": [i for log in [*selected, *supplements] for i in log["hit_ids"]],
    }


def coverage(audit, hits):
    """Count each eligible URL once, but keep every physical PDF check."""
    items, by_url = {}, defaultdict(list)
    stopped = stopped_hosts(audit)

    def entry(url):
        if url not in items:
            items[url] = {
                "id": "D" + short_id(url, 16), "url": url, "host": urlsplit(url).hostname,
                "origins": [], "origin_count": 0,
            }
        return items[url]

    for url, origin in leads(audit, hits):
        item = entry(url)
        item["origin_count"] += 1
        if len(item["origins"]) < MAX_ORIGINS:
            item["origins"].append(origin)
    for log in _receipts(audit, hits):
        entry(log["url"])
        by_url[log["url"]].append(log)
    if not items:
        return {}
    for url, item in items.items():
        logs = by_url[url]
        item.update(progress(logs))
        if item.get("sha256"):
            summary = occurrence_coverage(logs, digest=item["sha256"])
            missing = [r for r in summary if r["first_unquoted"]]
            gaps = [r for r in summary if r["first_context_gap"]]
            if summary:
                variants = defaultdict(set)
                for record in summary:
                    variants[record["page"]].add(record["text_sha256"])
                item["variant_pages"] = sorted(page for page, texts in variants.items() if len(texts) > 1)
                item["matched_occurrences"] = sum(r["total"] for r in summary)
                item["missing_occurrences"] = sum(r["missing"] for r in missing)
                item["edge_occurrences"] = sum(r["edge"] for r in summary)
                item["incomplete_terms"] = list(dict.fromkeys(r["term"] for r in gaps))
                if gaps:
                    item["gap_groups"] = len(gaps)
                    item["gap_examples"] = [
                        {key: gap[key] for key in (
                            "page", "term", "first_unquoted", "missing", "total", "edge", "first_context_gap"
                        )} for gap in gaps[:8]
                    ]
                    gap = gaps[0]
                    item["next_context"] = {
                        "term": gap["term"], "page": gap["page"], "ordinal": gap["first_context_gap"],
                    }
                if missing:
                    gap = missing[0]
                    item["next_occurrence"] = {
                        "term": gap["term"], "page": gap["page"], "ordinal": gap["first_unquoted"],
                    }
        item["reads"] = [log["ref"] for log in logs]
        item["versions"] = len({log["sha256"] for log in logs if log["status"] != "error"})
        item["failed"] = sum(log["status"] == "error" for log in logs)
        if logs and logs[-1]["status"] == "error":
            item["last_error"] = logs[-1]["reason"]
            item["state"] = "error"
        if item["host"] in stopped and item["next_page"]:
            item["state"] = "deferred"
    receipts = audit.get("pdf_reads", [])
    omitted = sum(row.get("pdf_links_omitted", 0)
                  for group in ("headlines", "reads") for row in audit.get(group, []))
    return {
        "omitted_links": omitted,
        "documents": len(items), "states": dict(Counter(item["state"] for item in items.values())),
        "reads": len(receipts), "failed": sum(log["status"] == "error" for log in receipts),
        "excerpts": sum(log["excerpts"] for log in receipts),
        "missing_occurrences": sum(row.get("missing_occurrences", 0) for row in items.values()),
        "edge_occurrences": sum(row.get("edge_occurrences", 0) for row in items.values()),
        "items": list(items.values()),
    }

def items_page(doc, *, status="", hosts=(), document="", matched_term="", unquoted=False,
               needs_context=False, limit=20, offset=0):
    """Inspect saved PDF leads and their per-page records offline."""
    if status and status not in STATES:
        raise ValueError("unknown PDF state")
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("choose 1–100 documents and a non-negative offset")
    catalog = doc.audit.get("pdf_coverage", {})
    items = catalog.get("items", [])
    if document and not any(r["id"] == document for r in items):
        raise ValueError("unknown document ID")
    by_url = defaultdict(list)
    for log in doc.audit.get("pdf_reads", []):
        by_url[log["url"]].append(log)
    selected = []
    for row in items:
        if ((document and row["id"] != document) or (status and row["state"] != status)
                or (unquoted and not row.get("missing_occurrences"))
                or (needs_context and not row.get("next_context"))
                or (hosts and row["host"] not in hosts)):
            continue
        if document or matched_term:
            logs = by_url[row["url"]]
            current = unquoted or needs_context
            occurrences = occurrence_coverage(logs, term=matched_term, digest=row["sha256"] if current else "")
            if unquoted:
                occurrences = [position for position in occurrences if position["missing"]]
            elif needs_context:
                occurrences = [position for position in occurrences if position["first_context_gap"]]
            if (matched_term or current) and not occurrences:
                continue
            row = {**row, "term_pages": occurrences}
        selected.append(row)
    page = selected[offset:offset + limit]
    shown = {row["url"] for row in page}
    logs = [log for log in doc.audit.get("pdf_reads", []) if log["url"] in shown]
    return {
        "total": len(selected), "offset": offset,
        "next_offset": offset + limit if offset + limit < len(selected) else None,
        "items": page,
        **({"pdf_reads": logs} if document else {}),
    }
