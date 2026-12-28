"""Supplement a saved search with explicit public publisher feeds or offline files."""

from __future__ import annotations

import hashlib
from collections import Counter
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

from .analysis import Research, assemble
from .batches import additional_batch
from .catalog import settings
from .details import phrase
from .exchange import MAX_LINES, load, supplementary_count
from .feed_discovery import MAX_PER_SITE, discover
from .model import short_id, term_key, utc
from .offsets import TextOffsets
from .publisher_terms import keywords
from .reader import PublisherSession, allowed_path, excerpt, trusted_host
from .syndication import MAX_BYTES, Entry, FeedError, parse_feed
from .transport import FetchError
from .urls import safe_url

FEED_TYPES = (
    "application/xml", "application/rss+xml", "application/atom+xml",
    "application/rdf+xml", "application/feed+json", "application/json", "text/xml", "text/plain",
)
MAX_FRAGMENTS = 3


def feed_url(value: str) -> str:
    """An explicit feed is the only extra URL contacted, apart from robots.txt."""
    safe = safe_url(value)
    if not safe or "#" in value or "?" in value:
        raise ValueError("use a public HTTPS feed path without query, fragment or credentials")
    host = trusted_host(urlsplit(safe).hostname)
    address = allowed_path(safe, {host})
    if not address:
        raise ValueError("use an exact, trusted public HTTPS feed URL without a custom port")
    return address


def _positions(fields, patterns):
    """Find the first occurrence per field, including text well past a preview."""
    found = {}
    for name, value in fields.items():
        folded = term_key(value)
        matches = []
        for term, pattern in patterns.items():
            match = pattern.search(folded)
            if match:
                matches.append((term, match.start(), match.end()))
        if matches:
            found[name] = (folded, matches)
    return found


def _snippets(item: Entry, patterns):
    fields = {"title": item.title, **item.fields}
    positions = _positions(fields, patterns)
    terms = list(dict.fromkeys(term for _, group in positions.values() for term, _, _ in group))
    title = item.title[:500]
    fragments = []
    covered = set()

    def add(name, start, text):
        if text and any(t == text for _, _, t in fragments):
            return
        fragments.append((name, start, text))
        folded = term_key(text)
        covered.update(t for t in terms if patterns[t].search(folded))

    # Every hit already carries the title. Prefer windows covering new terms.
    covered.update(t for t in terms if patterns[t].search(term_key(title)))
    for name, (folded, matches) in positions.items():
        raw = fields[name]
        offsets = None
        for term, start, end in matches:
            if len(fragments) >= MAX_FRAGMENTS or term in covered:
                continue
            if offsets is None:
                offsets = TextOffsets(raw, folded)
            offset = offsets.visible(start)
            length = offsets.visible(end) - offset
            i, passage = excerpt(raw, offset, length)
            add(name, i, passage)

    # If the title alone matched, or the caller kept every entry, show a
    # short description when present. Do not turn it into a publisher quote.
    if not fragments:
        name = next(iter(item.fields), "")
        if name:
            add(name, 0, item.fields[name][:300])
        else:
            add("title", 0, "")
    return terms, [t for t in terms if t not in covered], fragments


def _observe(cfg, log, rank, item, patterns, space):
    matched, omitted, snippets = _snippets(item, patterns)
    record = {
        "rank": rank,
        "title": item.title[:240],
        "url": item.url,
        "matched": matched,
        "observations": 0,
    }
    if item.published:
        record.update(published=item.published, date_kind=item.date_kind)
    if item.bad_date:
        record["invalid_date"] = True
    if item.withheld:
        record["withheld"] = list(item.withheld)
    if item.unread_content:
        record["unread_content"] = item.unread_content
    related = []
    for label, url in item.related:
        value = term_key(label)
        names = [name for name, pattern in patterns.items() if pattern.search(value)]
        if names:
            related.append({"text": label[:300], "url": url, "matched": names})
    if related:
        record.update(related=related[:5], remaining_related=max(0, len(related) - 5))
    if not item.url:
        record["status"] = "no_url"
    elif related and not matched and (not log["keep_all"] or not (item.title or item.fields)):
        record["status"] = "related_only"
    elif not item.title and not item.fields:
        record["status"] = "no_text"
    elif not matched and not log["keep_all"]:
        record["status"] = "no_match"
    elif space < len(snippets):
        record["status"] = "over_limit"
    else:
        record["status"] = "matched" if matched else "kept_unmatched"
        if omitted:
            record["unrepresented"] = omitted
        record["observations"] = len(snippets)
    if not record["observations"]:
        return record, []

    complete = {text for _, _, text in snippets}
    if len(item.title) > 500 or any(value not in complete for value in item.fields.values()):
        record["partial_text"] = True

    observations = []
    for field, start, snippet in snippets:
        source = {
            "id": log["id"], "entry": rank, "field": field,
            "start": start, "length": len(snippet), "sha256": log["sha256"],
            "url": log["url"],
            **({"partial_text": True} if record.get("partial_text") else {}),
            **({"unread_content": item.unread_content} if item.unread_content else {}),
            "terms": [
                t for t in matched if patterns[t].search(term_key(item.title[:500]))
                or patterns[t].search(term_key(snippet))
            ],
        }
        if not snippet:
            source["length"] = min(500, len(item.title))
        observations.append({
            "url": item.url, "title": item.title[:500] or item.url,
            "snippet": snippet, "publisher": log["label"],
            "query": cfg.topic, "lang": cfg.languages[0], "angle": "feed",
            "source": "feed/" + log["format"], "category": "feed", "kind": "feed_entry",
            "feed": source, "locator": f"{log['id']} #{rank} · {field}",
            "published": item.published, "date_kind": item.date_kind,
            "rank": rank, "page": 1, "via": "",
            "task": "feed/" + short_id([log["id"], log["sha256"]]),
            "fetched_at": log["checked_at"],
            **({"metadata_only": True} if not snippet else {}),
        })
    return record, observations


def _append(data, cfg, log, patterns, room):
    feed = parse_feed(data, log["url"])
    log.update(
        format=feed.format, encoding=feed.encoding, label=feed.label,
        sha256=hashlib.sha256(data).hexdigest(),
        entries=feed.total, examined=len(feed.entries), remaining=feed.total - len(feed.entries),
        has_more=feed.more, status="checked" if feed.total else "empty",
    )
    if feed.namespace_spaces:
        log["namespace_spaces"] = feed.namespace_spaces
    hits = []
    for rank, item in enumerate(feed.entries, 1):
        row, observations = _observe(cfg, log, rank, item, patterns, room - len(hits))
        log["items"].append(row)
        hits.extend(observations)
    counts = Counter(r["status"] for r in log["items"])
    log.update(
        counts=dict(counts),
        kept=counts["matched"] + counts["kept_unmatched"],
        matched=counts["matched"],
        invalid_dates=sum(bool(r.get("invalid_date")) for r in log["items"]),
        limited_snippets=sum(bool(r.get("unrepresented")) for r in log["items"]),
        related_entries=sum(bool(r.get("related")) for r in log["items"]),
        omitted_related=sum(r.get("remaining_related", 0) for r in log["items"]),
        withheld_entries=sum(bool(r.get("withheld")) for r in log["items"]),
        observations=len(hits),
    )
    return hits


def read_feeds(
    folder: Path, *, files=(), urls=(), publishers=(), terms=(), keep_all=False, timeout=10,
    headlines=False,
) -> Research:
    return _supplement(
        load(folder), files=files, urls=urls, publishers=publishers, terms=terms,
        keep_all=keep_all, timeout=timeout, headlines=headlines,
    )


def from_snapshots(doc: Research, contents, *, terms=(), keep_all=False) -> Research:
    """Parse only supplied bytes. Leave the caller's original in-memory run untouched."""
    if not isinstance(contents, (tuple, list)) or not all(isinstance(v, bytes) for v in contents):
        raise ValueError("provide a list of publisher feed snapshots as bytes")
    return _supplement(deepcopy(doc), snapshots=contents, terms=terms, keep_all=keep_all)


def planned_inputs(doc, client, hosts, terms):
    """Identify new homepages and pending feeds without opening any links."""
    selected, _ = keywords(doc.audit, terms)
    signature = tuple(map(term_key, selected))
    checks = [
        c for c in doc.audit.get("publisher_checks", [])
        if tuple(map(term_key, c.get("terms", []))) == signature
    ]
    checked = {c["url"] for c in checks}
    inspected = {
        row["url"] for row in doc.audit.get("headlines", [])
        if row["input"] in ("publisher", "url")
        and tuple(map(term_key, row.get("terms", []))) == signature
    }
    fresh, urls, missing_lists = [], [], []
    for host in hosts:
        home = "https://" + host + "/"
        if home not in checked:
            fresh.append(host)
            continue
        if host in client.stopped:
            continue
        # A feeds-only run inspected the homepage for RSS links but did
        # not keep the HTML. Check its article labels once, without
        # resubmitting its completed feed requests.
        if home not in inspected and any(c["url"] == home and c["status"] != "error" for c in checks):
            missing_lists.append(home)
        pending = []
        for check in checks:
            if check["url"] != home:
                continue
            for url in check["pending"]:
                if not url or allowed_path(url, {host}) != url:
                    raise ValueError("inconsistent advertised feed host or path")
                if url not in pending:
                    pending.append(url)
        urls.extend(pending[:MAX_PER_SITE])
    return fresh, urls, missing_lists


def visit_publishers(doc, client, hosts, terms):
    """Use one homepage fetch for both lists and feeds, then advance saved feeds."""
    fresh, urls, missing_lists = planned_inputs(doc, client, hosts, terms)
    if missing_lists:
        from .headlines import visit_pages

        doc = visit_pages(doc, client, missing_lists, terms)
    if fresh or urls:
        doc = _supplement(
            doc, publishers=fresh, urls=urls, terms=terms, headlines=bool(fresh),
            timeout=client.timeout, client=client,
        )
    return doc


def _supplement(
    doc, *, files=(), urls=(), publishers=(), snapshots=(), terms=(), keep_all=False, timeout=10,
    headlines=False, client=None,
):
    count = len(files) + len(urls) + len(publishers) + len(snapshots)
    if not 1 <= count <= 8 or not 1 <= timeout <= 30:
        raise ValueError("feeds needs 1–8 inputs and a 1–30 second timeout")
    # Validate every supplied address and path before any request.
    homes = [trusted_host(host) for host in publishers]
    if headlines and not homes:
        raise ValueError("use --headlines with --publisher to inspect homepage links")
    if len(homes) > 4 or len(set(homes)) != len(homes):
        raise ValueError("supply up to four distinct trusted publishers")
    addresses = [feed_url(url) for url in urls]
    paths = [Path(path) for path in files]
    if len(set(addresses)) != len(addresses) or len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("give each feed URL or file only once")
    if any(not path.is_file() for path in paths):
        raise ValueError("a supplied feed file is missing or is not a regular file")
    cfg = settings(**doc.audit["settings"])
    selected, excess = keywords(doc.audit, terms)
    patterns = {term: phrase(term) for term in selected}
    old = doc.audit.get("feeds", [])
    logs, hits = [], []
    hosts = {urlsplit(address).hostname for address in addresses}
    supplied = set(addresses)
    if client is None:
        client = PublisherSession(doc.audit, hosts.union(homes), timeout)
    else:
        if not hosts.union(homes).issubset(client.hosts):
            raise ValueError("publisher input is outside the chosen hosts")
        signature = tuple(map(term_key, selected))
        supplied.update(
            row["url"] for row in old if row["url"]
            and tuple(map(term_key, row.get("terms", []))) == signature
        )
    captured = {} if headlines else None
    capacity = 8 - len(paths) - len(addresses) - len(snapshots)
    checks, extra = discover(client, homes, supplied, capacity, capture=captured)
    for check in checks:
        check["terms"] = selected
    space = MAX_LINES - supplementary_count(doc.hits)
    inputs = [("file", p, "") for p in paths] + [("snapshot", data, "") for data in snapshots]
    inputs.extend(("publisher" if u in extra else "url", None, u) for u in addresses + extra)
    for index, (kind, local, url) in enumerate(inputs, 1):
        log = {
            "id": f"F{len(old) + index}", "url": url, "input": kind,
            "checked_at": utc(), "terms": selected, "omitted_terms": excess, "keep_all": keep_all,
            "status": "error", "items": [],
        }
        logs.append(log)
        try:
            if kind == "snapshot":
                data = local
            elif kind == "file":
                with local.open("rb") as f:
                    data = f.read(MAX_BYTES + 1)
            else:
                data = client.get(url, FEED_TYPES, MAX_BYTES)
            hits.extend(_append(data, cfg, log, patterns, space - len(hits)))
        except FetchError as exc:
            log["reason"] = exc.reason
            if exc.stop or exc.delay:
                log["host_stopped"] = True
            if exc.delay:
                log["retry_after_seconds"] = exc.delay
        except FeedError as exc:
            log["reason"] = str(exc)
        except OSError:
            log["reason"] = "file_unavailable"
    updated = {**doc.audit, "feeds": [*old, *logs], "feeds_at": utc()}
    if checks:
        updated["publisher_checks"] = [*doc.audit.get("publisher_checks", []), *checks]
    lists = []
    if headlines:
        from .headlines import collect

        inputs = [("publisher", c["url"], captured.get(c["url"], c)) for c in checks]
        lists, extra_hits = collect(doc, cfg, inputs, selected, excess, reserved=len(hits))
        updated["headlines"] = [*doc.audit.get("headlines", []), *lists]
        updated["headlines_at"] = updated["feeds_at"]
        hits.extend(extra_hits)
    additional_batch(updated, hits, [*logs, *checks, *lists], "feeds", updated["feeds_at"])
    return assemble(cfg, updated, [*doc.hits, *hits])
