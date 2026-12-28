"""Add unopened links from deliberately selected public publisher pages."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

from .analysis import Research, assemble
from .batches import additional_batch
from .catalog import settings
from .details import phrase
from .exchange import MAX_LINES, load, supplementary_count
from .headline_parser import MAX_MATCHES, MAX_SAVED, scan
from .model import short_id, utc
from .publisher_terms import keywords
from .publisher_text import decode
from .reader import PublisherSession, trusted_host
from .syndication import MAX_BYTES
from .transport import FetchError
from .urls import allowed_path, safe_url

HTML = ("text/html", "application/xhtml+xml")


def page_url(value):
    safe = safe_url(value)
    if not safe or "#" in value or "?" in value:
        raise ValueError("supply an exact public HTTPS page without credentials, query or fragment")
    host = trusted_host(urlsplit(safe).hostname)
    page = allowed_path(safe, {host})
    if not page:
        raise ValueError("choose a trusted public HTTPS list page without a custom port")
    return page


def _append(cfg, log, data, patterns, room):
    if len(data) > MAX_BYTES:
        raise FetchError("response_too_large")
    try:
        text, encoding = decode(data, html=True)
    except UnicodeError as exc:
        raise FetchError("unsupported_encoding") from exc
    from .pdf_links import attachments

    parsed = scan(text, log["url"], patterns, max_matches=log["max_matches"])
    log.update(
        **parsed, status="checked" if parsed["matches"] else "empty", encoding=encoding,
        sha256=hashlib.sha256(data).hexdigest(),
    )
    log.update(attachments(text, log["url"], patterns))
    found = []
    for row in log["items"]:
        if row["status"] != "candidate":
            continue
        if len(found) >= room:
            row["status"] = "over_limit"
            continue
        origin = {
            "id": log["id"], "entry": row["rank"], "field": row["field"],
            "sha256": log["sha256"], "terms": row["terms"],
        }
        found.append({
            "url": row["url"], "title": row["title"], "snippet": "",
            "query": cfg.topic, "lang": cfg.languages[0], "angle": "headline",
            "publisher": urlsplit(log["url"]).hostname, "source": "publisher/links",
            "category": "headline", "kind": "outbound_link", "headline": origin,
            "via": log["url"], "rank": row["rank"], "page": 1,
            "locator": f"{log['id']} #{row['rank']} · {row['field']}",
            "task": "headline/" + short_id([log["id"], log["url"], log["sha256"]]),
            "published": "", "date_kind": "", "fetched_at": log["checked_at"],
        })
    return found


def collect(doc, cfg, inputs, terms, excess, *, client=None, reserved=0, max_matches=MAX_MATCHES):
    """An already received homepage can be shared with feed discovery without refetching."""
    if type(max_matches) is not int or not 1 <= max_matches <= MAX_SAVED // max(1, len(inputs)):
        raise ValueError(f"choose a positive max-matches. Pages times this limit must not exceed {MAX_SAVED}")
    patterns = {term: phrase(term) for term in terms}
    room = MAX_LINES - supplementary_count(doc.hits) - reserved
    offset = len(doc.audit.get("headlines", []))
    logs, hits = [], []
    for index, (kind, url, value) in enumerate(inputs, 1):
        log = {
            "id": f"H{offset + index}", "url": url, "input": kind,
            "terms": terms, "omitted_terms": excess, "checked_at": utc(),
            "status": "error", "items": [], "max_matches": max_matches,
        }
        logs.append(log)
        try:
            if kind == "url":
                data = client.get(url, HTML, MAX_BYTES, discovery=True)
            elif kind == "file":
                with value.open("rb") as stream:
                    data = stream.read(MAX_BYTES + 1)
            elif isinstance(value, bytes):
                data = value
            else:
                # An unavailable homepage was already recorded during feed discovery.
                for key in ("reason", "host_stopped", "retry_after_seconds", "checked_at"):
                    if key in value:
                        log[key] = value[key]
                continue
            hits.extend(_append(cfg, log, data, patterns, room - len(hits)))
        except FetchError as exc:
            log["reason"] = exc.reason
            if exc.stop or exc.delay:
                log["host_stopped"] = True
            if exc.delay:
                log["retry_after_seconds"] = exc.delay
        except OSError:
            log["reason"] = "file_unavailable"
    return logs, hits


def read_headlines(folder: Path, *, urls=(), snapshots=(), terms=(), timeout=10, max_matches=MAX_MATCHES) -> Research:
    if not 1 <= len(urls) + len(snapshots) <= 4 or not 1 <= timeout <= 30:
        raise ValueError("headlines needs 1–4 pages and a 1–30 second timeout")
    pages = [page_url(url) for url in urls]
    local = [(page_url(base), Path(path)) for base, path in snapshots]
    if len(set(pages)) != len(pages) or len(set(local)) != len(local):
        raise ValueError("supply each page or snapshot only once")
    if any(not path.is_file() for _, path in local):
        raise ValueError("a saved publisher page is missing or is not a regular file")
    doc = load(folder)
    client = PublisherSession(doc.audit, {urlsplit(url).hostname for url in pages}, timeout)
    inputs = [("file", base, path) for base, path in local]
    inputs.extend(("url", url, None) for url in pages)
    return _supplement(doc, inputs, terms, client, max_matches)


def visit_pages(doc, client, pages, terms):
    """Inspect previously unrecorded homepage labels for an automatic pass."""
    return _supplement(doc, [("url", url, None) for url in pages], terms, client)


def from_snapshots(doc: Research, snapshots, *, terms=()) -> Research:
    """Use base URLs only to resolve relative links. Never contact these publishers."""
    if not 1 <= len(snapshots) <= 4:
        raise ValueError("supply 1–4 publisher page snapshots")
    inputs = [("snapshot", page_url(url), data) for url, data in snapshots]
    if not all(isinstance(data, bytes) for _, _, data in inputs):
        raise ValueError("supply page snapshots as bytes")
    if len(set(inputs)) != len(inputs):
        raise ValueError("supply each snapshot only once")
    return _supplement(deepcopy(doc), inputs, terms, None)


def _supplement(doc, inputs, terms, client, max_matches=MAX_MATCHES):
    cfg = settings(**doc.audit["settings"])
    selected, excess = keywords(doc.audit, terms)
    logs, hits = collect(doc, cfg, inputs, selected, excess, client=client, max_matches=max_matches)
    updated = {
        **doc.audit, "headlines": [*doc.audit.get("headlines", []), *logs],
        "headlines_at": utc(),
    }
    additional_batch(updated, hits, logs, "headlines", updated["headlines_at"])
    return assemble(cfg, updated, [*doc.hits, *hits])
