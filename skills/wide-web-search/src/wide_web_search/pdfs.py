"""Bounded PDF checks. Only explicitly chosen exact publishers can receive a request."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from .analysis import assemble
from .batches import additional_batch
from .catalog import settings
from .details import phrase
from .exchange import MAX_LINES, supplementary_count
from .model import short_id, utc
from .pdf_extract import MAX_FILE_BYTES, MAX_PAGES, extract, require_poppler
from .pdf_index import address, label_terms, locator, progress, term_set
from .pdf_occurrences import MAX_EXCERPTS, MAX_RECOVERY, plan_recovery
from .pdf_text import inspect_pages
from .publisher_terms import keywords
from .reader import PublisherSession, trusted_host
from .transport import FetchError

MAX_FILES = 4
DEFAULT_PAGES = 12


def check_converter():
    try:
        require_poppler()
    except FetchError as exc:
        raise ValueError(
            "PDF reading needs Poppler's pdfinfo and pdftotext on PATH. "
            "For page-separated UTF-8 text, use pdfs --text instead"
        ) from exc


def _bounds(limit, pages):
    if type(limit) is not int or not 1 <= limit <= MAX_FILES:
        raise ValueError(f"choose 1–{MAX_FILES} PDF files")
    if type(pages) is not int or not 1 <= pages <= MAX_PAGES:
        raise ValueError(f"choose 1–{MAX_PAGES} pages per PDF")


def _history(doc):
    result = defaultdict(list)
    for row in doc.audit.get("pdf_reads", []):
        result[row["url"]].append(row)
    return result


def _slice(history, terms, method, digest, first, limit):
    """Auto-resume the first gap, without repeating a later, already checked slice."""
    if first is not None:
        return first, limit
    known = progress(history, terms, digest=digest, method=method)
    start = known["next_page"]
    if start is None:
        raise ValueError("these PDF pages were already checked. Use --first-page for an explicit recheck")
    keys = term_set(terms)
    for row in history:
        if (row["status"] != "error" and "recovery_limit" not in row and row["method"] == method
                and row["sha256"] == digest and term_set(row["terms"]) == keys
                and row["first_page"] > start):
            limit = min(limit, row["first_page"] - start)
    return start, limit


def queue(doc, hosts, terms, *, stopped=(), url="", first=None):
    """Plan from saved metadata alone. A local source label is not a fetch instruction."""
    by_url = _history(doc)
    candidates = doc.audit.get("pdf_coverage", {}).get("items", [])
    if url:
        candidates = [{"url": url, "host": urlsplit(url).hostname, "origin_count": 1}]
    selected, deferred, failed = [], [], []
    patterns = {t: phrase(t) for t in terms}
    keys = term_set(terms)
    for item in candidates:
        target, host = item["url"], item["host"]
        history = [row for row in by_url[target] if row["method"] == "publisher"]
        if host not in hosts or not (item["origin_count"] or history):
            continue
        state = progress(history, terms, method="publisher")
        if not first and state["next_page"] is None:
            continue
        if host in stopped:
            deferred.append(target)
            continue
        last = next((log for log in reversed(history) if term_set(log["terms"]) == keys), None)
        if not url and last and last["status"] == "error":
            failed.append(target)
            continue
        labels = [row["title"] for row in item.get("origins", [])]
        hints = label_terms(target, labels, patterns)
        selected.append({
            "url": target, "first_page": first or state["next_page"],
            **({"target_terms": hints} if hints else {}),
        })
    # Prefer relevant names, then a new first page over another slice on a tie.
    selected.sort(key=lambda item: (-len(item.get("target_terms", [])), item["first_page"]))
    return selected, deferred, failed


def _validate_focus(terms, first, occurrence, recover, url):
    if recover is not None and (
        type(recover) is not int or not 1 <= recover <= MAX_RECOVERY
        or first is not None or occurrence is not None or not url
    ):
        raise ValueError(f"choose --recover 1–{MAX_RECOVERY} with one --url and no --first-page or --occurrence")
    if occurrence is not None and (
        type(occurrence) is not int or occurrence < 1 or len(terms) != 1 or not first
    ):
        raise ValueError("a positive occurrence requires a single --term and an explicit --first-page")


def _prepare(doc, history, terms, pages, recover):
    selected, omitted = keywords(doc.audit, terms)
    if recover is None:
        return selected, omitted, None
    plan = plan_recovery(history, selected if terms else (), pages, recover)
    return plan.terms, plan.omitted, plan


def _read(doc, data, log, history, first, pages, occurrence=None, recovery=None):
    terms, method = log["terms"], log["method"]
    digest = hashlib.sha256(data).hexdigest()
    if recovery:
        log["recovery_limit"] = recovery.limit
        if digest != recovery.digest:
            raise FetchError("pdf_edition_changed")
        start, count = recovery.first, recovery.pages
    else:
        start, count = _slice(history, terms, method, digest, first, pages)
    if occurrence:
        count = 1
        log["requested_occurrence"] = occurrence
    part = extract(data, start, count, text=method == "local_text")
    proof, quotes = inspect_pages(part, terms, occurrence=occurrence, recovery=recovery)
    log.update(proof, sha256=digest, excerpts=len(quotes), checked_at=utc())
    log["status"] = "matched" if proof["matches"] else "no_match"
    if len(part.text) == len(proof["blank_pages"]):
        log["status"] = "no_text"
    cfg = doc.audit["settings"]
    hits = []
    for q in quotes:
        passage = q["text"]
        hits.append({
            "url": log["url"], "title": log["url"], "query": cfg["topic"],
            "lang": cfg["languages"][0], "rank": q["page"], "source": "pdf",
            "category": "document", "kind": "pdf_excerpt", "snippet": passage,
            "publisher": urlsplit(log["url"]).hostname, "page": q["page"],
            "task": "pdf/" + log["key"], "angle": "pdf", "via": "", "quote": passage,
            "locator": locator(q["page"], q["offset"], len(passage)),
            "published": "", "date_kind": "unknown", "fetched_at": log["checked_at"],
            "pdf": {
                "key": log["key"], "offset": q["offset"], "sha256": digest,
                "terms": q["terms"], "ordinals": q["ordinals"], "method": method,
                "context_ordinals": q["context_ordinals"],
            },
        })
    return hits


def _log(url, terms, omitted, method, number):
    stamp = utc()
    return {
        "key": short_id([url, terms, method, stamp, number]),
        "url": url, "method": method, "terms": terms, "omitted_terms": omitted,
        "started": stamp, "status": "error", "excerpts": 0,
    }


def _finish(doc, receipts, hits):
    if not receipts:
        return doc
    if supplementary_count(doc.hits) + len(hits) > MAX_LINES:
        raise ValueError("too many supplementary records")
    audit = {**doc.audit, "pdf_reads": [*doc.audit.get("pdf_reads", []), *receipts]}
    additional_batch(audit, hits, receipts, "pdfs", utc())
    return assemble(settings(**audit["settings"]), audit, [*doc.hits, *hits])


def local_pages(doc, data: bytes, url: str, *, terms=(), pages=DEFAULT_PAGES, first=None,
                text=False, occurrence=None, recover=None):
    """Check a caller-supplied document or UTF-8 transcript without any network access."""
    target = address(url)
    if not target:
        raise ValueError("supply the original public HTTPS PDF URL without a query")
    _bounds(1, pages)
    _validate_focus(terms, first, occurrence, recover, url)
    if first is not None and (type(first) is not int or first < 1):
        raise ValueError("choose a positive first page")
    history = _history(doc)[target]
    selected, omitted, recovery = _prepare(doc, history, terms, pages, recover)
    method = "local_text" if text else "local_pdf"
    log = _log(target, selected, omitted, method, len(doc.audit.get("pdf_reads", [])))
    try:
        hits = _read(doc, data, log, history, first, pages, occurrence, recovery)
    except FetchError as exc:
        if exc.reason == "poppler_unavailable":
            raise ValueError("install Poppler or supply page-separated UTF-8 with --text") from exc
        raise ValueError(f"cannot read the supplied file ({exc.reason})") from exc
    return _finish(doc, [log], hits)


def visit_publishers(doc, client, terms, limit, pages, *, url="", first=None,
                     require_work=False, occurrence=None, recover=None):
    """One slice per PDF per invocation, through the same paced publisher session."""
    _bounds(limit, pages)
    _validate_focus(terms, first, occurrence, recover, url)
    history = _history(doc)
    selected, omitted, recovery = _prepare(doc, history.get(url, ()), terms, pages, recover)
    planned, deferred, _ = queue(
        doc, client.hosts, selected, stopped=client.stopped,
        url=url, first=recovery.first if recovery else first,
    )
    if not planned:
        if require_work:
            if deferred:
                raise ValueError("the selected PDF host has stopped. Check its publisher log")
            raise ValueError("no pending PDF pages on these publishers. Check pdf-items or specify a PDF URL")
        return doc
    max_excerpts = recovery.limit if recovery else MAX_EXCERPTS
    receipts, hits = [], []
    for entry in planned:
        if len(receipts) >= limit:
            break
        target = entry["url"]
        host = urlsplit(target).hostname
        if host in client.stopped:
            continue
        if supplementary_count(doc.hits) + len(hits) + max_excerpts > MAX_LINES:
            if require_work and not receipts:
                raise ValueError("too many supplementary records")
            break
        number = len(doc.audit.get("pdf_reads", [])) + len(receipts)
        log = _log(target, selected, omitted, "publisher", number)
        receipts.append(log)
        try:
            data = client.get(target, ("application/pdf",), size=MAX_FILE_BYTES, pdf=True)
            hits.extend(_read(doc, data, log, history[target], first, pages, occurrence, recovery))
        except FetchError as exc:
            log["reason"] = exc.reason
            if host in client.stopped:
                log["host_stopped"] = True
                if exc.delay:
                    log["retry_after_seconds"] = exc.delay
    return _finish(doc, receipts, hits)


def check_pdfs(doc, *, file: Path | None = None, text: Path | None = None, hosts=(), url="",
               terms=(), pages=DEFAULT_PAGES, first=None, limit=1, timeout=10, occurrence=None, recover=None):
    """CLI entry. No remote URL from the report can select a local file or program."""
    _bounds(limit, pages)
    _validate_focus(terms, first, occurrence, recover, url)
    if first is not None and (type(first) is not int or first < 1 or not url):
        raise ValueError("--first-page requires one --url and a positive physical page number")
    if url and (not address(url) or limit != 1):
        raise ValueError("choose one public HTTPS .pdf URL without a query")
    if file is not None or text is not None:
        if hosts or not url or (file is not None and text is not None):
            raise ValueError("supply one --file or --text and its original --url without --publisher")
        path = file if file is not None else text
        if not path.is_file():
            raise ValueError("use a regular file for PDF or page text")
        with path.open("rb") as stream:
            payload = stream.read(MAX_FILE_BYTES + 1)
        return local_pages(doc, payload, url, terms=terms, first=first, pages=pages,
                           text=text is not None, occurrence=occurrence, recover=recover)
    if not 1 <= len(hosts) <= 4 or not 1 <= timeout <= 30:
        raise ValueError("choose 1–4 exact publishers and a 1–30 second timeout")
    chosen = {trusted_host(h) for h in hosts}
    target = address(url) if url else ""
    if target and urlsplit(target).hostname not in chosen:
        raise ValueError("--url must be on an explicitly chosen PDF publisher")
    check_converter()
    return visit_publishers(
        doc, PublisherSession(doc.audit, chosen, timeout), terms, limit, pages,
        url=target, first=first, require_work=True, occurrence=occurrence, recover=recover,
    )
