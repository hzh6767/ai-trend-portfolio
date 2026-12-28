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
from .pdf_extract import (
    MAX_FILE_BYTES,
    MAX_PAGE_CHARS,
    MAX_PAGES,
    extract,
    page_text,
    require_poppler,
)
from .pdf_index import address, checked_before, label_terms, locator, next_slice, term_set
from .pdf_occurrences import MAX_EXCERPTS, MAX_RECOVERY, plan_recovery
from .pdf_ocr import MAX_OCR_PAGES, compare_images, markers, recognize, replay_scales, require_ocr
from .pdf_text import inspect_pages
from .publisher_terms import keywords
from .reader import PublisherSession, trusted_host
from .transport import FetchError

MAX_FILES = 4
DEFAULT_PAGES = 12


def check_converter(ocr=None):
    try:
        require_poppler()
    except FetchError as exc:
        raise ValueError(
            "PDF reading needs Poppler's pdfinfo and pdftotext on PATH. "
            "For page-separated UTF-8 text, use pdfs --text instead"
        ) from exc
    if ocr is not None:
        require_ocr(ocr)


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


def _slice(history, terms, method, digest, first, limit, ocr, ocr_all):
    if first is not None:
        return first, limit
    start, limit = next_slice(history, terms, method, limit, digest=digest, ocr=ocr, ocr_all=ocr_all)
    if start is None:
        raise ValueError("these PDF pages were already checked. Use --first-page for an explicit recheck")
    return start, limit


def queue(doc, hosts, terms, *, stopped=(), url="", first=None, ocr=None, ocr_all=False):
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
        start, _ = next_slice(history, terms, "publisher", 1, ocr=ocr, ocr_all=ocr_all)
        if not first and start is None:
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
            "url": target, "first_page": first or start,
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


def _prepare(doc, history, terms, pages, recover, ocr):
    selected, omitted = keywords(doc.audit, terms)
    if recover is None:
        return selected, omitted, None
    plan = plan_recovery(history, selected if terms else (), pages, recover, ocr=ocr)
    return plan.terms, plan.omitted, plan


def _read(doc, data, log, history, first, pages, occurrence, recovery, ocr, ocr_all):
    terms, method = log["terms"], log["method"]
    digest = hashlib.sha256(data).hexdigest()
    if recovery:
        log["recovery_limit"] = recovery.limit
        if digest != recovery.digest:
            raise FetchError("pdf_edition_changed")
        start, count = recovery.first, recovery.pages
    else:
        start, count = _slice(history, terms, method, digest, first, pages, ocr, ocr_all)
    if occurrence:
        count = 1
        log["requested_occurrence"] = occurrence
    part = extract(data, start, count, text=method == "local_text")
    receipts, hits = [], []
    receipt, alternate = {}, None
    if ocr:
        if recovery:
            # A recheck must reproduce the exact marked pages, even if a
            # readable header previously hid an image containing the body.
            scales = replay_scales(recovery, ocr)
            part, receipt = recognize(data, part, ocr, targets=scales, full=bool(scales), scales=scales)
            changes = {p: t["ocr_disagreement"] for (p, _), t in recovery.targets.items() if t.get("ocr_disagreement")}
            for record in receipt["pages"]:
                if record["page"] in changes:
                    record["disagreement"] = changes[record["page"]]
        else:
            if (ocr_all and not occurrence
                    and any(page_text(t[:MAX_PAGE_CHARS]) for t in part.text)
                    and not checked_before(history, log, digest, start, len(part.text))):
                native = {**log, "key": short_id([log["key"], "native"])}
                hits.extend(_record(doc, part, native, digest, {}))
                receipts.append(native)
            part, receipt = recognize(data, part, ocr, full=ocr_all)
            if receipt["pages"]:
                alternate = compare_images(data, part, receipt, log["key"])
    try:
        hits.extend(_record(doc, part, log, digest, receipt, occurrence, recovery))
    except ValueError:
        if not occurrence or not alternate:
            raise
        # A focused mention may be absent at the first size.
        second, extra = alternate
        extra.pop("compared_to")
        hits.extend(_record(doc, second, log, digest, extra, occurrence))
    receipts.append(log)
    if alternate and not occurrence:
        second, extra = alternate
        check = _log(log["url"], terms, log["omitted_terms"], method, [log["key"], "comparison"])
        hits.extend(_record(doc, second, check, digest, extra, baseline=log["occurrences"]))
        receipts.append(check)
    return receipts, hits


def _record(doc, part, log, digest, receipt, occurrence=None, recovery=None, baseline=None):
    terms, method = log["terms"], log["method"]
    observed = markers(receipt)
    proof, quotes = inspect_pages(part, terms, occurrence=occurrence, recovery=recovery, baseline=baseline)
    if receipt.get("pages"):
        log["ocr"] = receipt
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
                **({"ocr": observed[q["page"]]} if q["page"] in observed else {}),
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
                text=False, occurrence=None, recover=None, ocr=None, ocr_all=False):
    """Check a caller-supplied document or UTF-8 transcript without any network access."""
    target = address(url)
    if not target:
        raise ValueError("supply the original public HTTPS PDF URL without a query")
    _bounds(1, pages)
    _validate_focus(terms, first, occurrence, recover, url)
    if first is not None and (type(first) is not int or first < 1):
        raise ValueError("choose a positive first page")
    if ocr_all and not ocr:
        raise ValueError("choose a language for full-page OCR")
    if ocr is not None:
        if text:
            raise ValueError("--ocr requires a PDF, not a --text transcript")
        check_converter(ocr)
        pages = min(pages, MAX_OCR_PAGES)
    history = _history(doc)[target]
    selected, omitted, recovery = _prepare(doc, history, terms, pages, recover, ocr)
    method = "local_text" if text else "local_pdf"
    log = _log(target, selected, omitted, method, len(doc.audit.get("pdf_reads", [])))
    try:
        records, hits = _read(doc, data, log, history, first, pages, occurrence, recovery, ocr, ocr_all)
    except FetchError as exc:
        if exc.reason == "poppler_unavailable":
            raise ValueError("install Poppler or supply page-separated UTF-8 with --text") from exc
        raise ValueError(f"cannot read the supplied file ({exc.reason})") from exc
    return _finish(doc, records, hits)


def visit_publishers(doc, client, terms, limit, pages, *, url="", first=None,
                     require_work=False, occurrence=None, recover=None, ocr=None, ocr_all=False, cache=None):
    """One slice per PDF per invocation, through the same paced publisher session."""
    _bounds(limit, pages)
    _validate_focus(terms, first, occurrence, recover, url)
    if ocr_all and not ocr:
        raise ValueError("choose a language for full-page OCR")
    if ocr is not None:
        pages = min(pages, MAX_OCR_PAGES)
    history = _history(doc)
    selected, omitted, recovery = _prepare(doc, history.get(url, ()), terms, pages, recover, ocr)
    planned, deferred, _ = queue(
        doc, client.hosts, selected, stopped=client.stopped,
        url=url, first=recovery.first if recovery else first, ocr=ocr, ocr_all=ocr_all,
    )
    if not planned:
        if require_work:
            if deferred:
                raise ValueError("the selected PDF host has stopped. Check its publisher log")
            raise ValueError("no pending PDF pages on these publishers. Check pdf-items or specify a PDF URL")
        return doc
    views = 1 + int(bool(ocr)) + int(bool(ocr_all))
    max_excerpts = recovery.limit if recovery else MAX_EXCERPTS * views
    receipts, hits = [], []
    downloads = 0
    for entry in planned:
        if downloads >= limit:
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
        downloads += 1
        try:
            reused = cache is not None and target in cache
            if reused:
                data, downloaded = cache[target]
                cache.move_to_end(target)
            else:
                data = client.get(target, ("application/pdf",), size=MAX_FILE_BYTES, pdf=True)
                downloaded = utc()
            records, excerpts = _read(doc, data, dict(log), history[target], first, pages, occurrence, recovery, ocr, ocr_all)
            if cache is not None:
                # One invocation only. Advance through the same bytes on
                # later rounds, and keep the download time on every quote.
                if not reused:
                    if len(cache) >= MAX_FILES:
                        cache.popitem(last=False)
                    cache[target] = data, downloaded
                for row in records:
                    row.update(reused=reused, downloaded_at=downloaded)
                for hit in excerpts:
                    hit["fetched_at"] = downloaded
            receipts.extend(records)
            hits.extend(excerpts)
        except FetchError as exc:
            receipts.append(log)
            log["reason"] = exc.reason
            if host in client.stopped:
                log["host_stopped"] = True
                if exc.delay:
                    log["retry_after_seconds"] = exc.delay
    return _finish(doc, receipts, hits)


def check_pdfs(doc, *, file: Path | None = None, text: Path | None = None, hosts=(), url="",
               terms=(), pages=DEFAULT_PAGES, first=None, limit=1, timeout=10, occurrence=None, recover=None, ocr=None, ocr_all=False):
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
                           text=text is not None, occurrence=occurrence, recover=recover, ocr=ocr, ocr_all=ocr_all)
    if not 1 <= len(hosts) <= 4 or not 1 <= timeout <= 30:
        raise ValueError("choose 1–4 exact publishers and a 1–30 second timeout")
    chosen = {trusted_host(h) for h in hosts}
    target = address(url) if url else ""
    if target and urlsplit(target).hostname not in chosen:
        raise ValueError("--url must be on an explicitly chosen PDF publisher")
    check_converter(ocr)
    return visit_publishers(
        doc, PublisherSession(doc.audit, chosen, timeout), terms, limit, pages,
        url=target, first=first, require_work=True, occurrence=occurrence, recover=recover, ocr=ocr, ocr_all=ocr_all,
    )
