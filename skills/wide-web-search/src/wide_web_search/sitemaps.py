"""Use explicitly chosen public sitemaps to supplement a saved search with unopened links."""

from __future__ import annotations

from collections import defaultdict, deque
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

from .analysis import Research, assemble
from .batches import additional_batch
from .catalog import settings
from .details import phrase
from .exchange import MAX_LINES, load, supplementary_count
from .headline_parser import MAX_MATCHES, MAX_SAVED
from .model import short_id, unique, utc
from .publisher_terms import keywords
from .reader import PublisherSession, trusted_host
from .sitemap_parser import MAX_BYTES, MAX_CHILDREN, XML_TYPES, scan_map
from .sitemap_queue import children, key, pending
from .transport import FetchError
from .urls import allowed_map, safe_url

MAX_FILES = 12


def map_url(value):
    safe = safe_url(value)
    if safe:
        url = allowed_map(value, {trusted_host(urlsplit(safe).hostname)})
        if url:
            return url
    raise ValueError("supply an exact public HTTPS sitemap without credentials, query or fragment")


def _failed(log, exc):
    log["reason"] = exc.reason
    if exc.stop or exc.delay:
        log["host_stopped"] = True
    if exc.delay:
        log["retry_after_seconds"] = exc.delay


def _discover(client, host, terms, omitted):
    check = {
        "url": "https://" + host + "/robots.txt", "checked_at": utc(),
        "terms": terms, "omitted_terms": omitted, "status": "error",
        "declared": 0, "withheld": 0, "remaining": 0, "duplicates": 0, "roots": [],
    }
    try:
        values = client.sitemap_urls(host)
    except FetchError as exc:
        _failed(check, exc)
        return check
    links = [link for value in values if (link := allowed_map(value, {host}))]
    roots = unique(links)
    check.update(
        status="declared" if roots else "none", declared=len(values),
        withheld=len(values) - len(links), remaining=max(0, len(roots) - MAX_CHILDREN),
        duplicates=len(links) - len(roots), roots=roots[:MAX_CHILDREN],
    )
    return check


def _inspect(log, data, cfg, room):
    patterns = {t: phrase(t) for t in log["terms"]}
    parsed = scan_map(data, log["url"], patterns, max_matches=log["max_matches"])
    log.update(**parsed, status="checked" if parsed["entries"] else "empty")
    hits = []
    for row in log["items"]:
        if row["status"] != "candidate":
            continue
        if len(hits) >= room:
            row["status"] = "over_limit"
            continue
        origin = {
            "id": log["id"], "entry": row["rank"], "field": row["field"],
            "sha256": log["sha256"], "terms": row["terms"],
            **{k: row[k] for k in ("lastmod", "lastmod_local", "news_published", "news_published_local")
               if k in row},
        }
        hits.append({
            "url": row["url"], "title": row["title"], "snippet": "",
            "query": cfg.topic, "lang": cfg.languages[0], "angle": "sitemap",
            "publisher": urlsplit(log["url"]).hostname, "source": "publisher/sitemap",
            "category": "sitemap", "kind": "outbound_link", "sitemap": origin,
            "via": log["url"], "rank": row["rank"], "page": 1,
            "locator": f"{log['id']} #{row['rank']} · {row['field']}",
            "task": "sitemap/" + short_id([log["id"], log["url"], log["sha256"]]),
            # Only a Google News publication tag describes a publication date.
            "published": row.get("news_published", "")[:10],
            "date_kind": "published" if "news_published" in row else "",
            "fetched_at": log["checked_at"],
        })
    return hits


def _limits(files, matches):
    if type(files) is not int or not 1 <= files <= MAX_FILES:
        raise ValueError(f"choose 1–{MAX_FILES} files")
    if type(matches) is not int or not 1 <= matches <= MAX_SAVED // files:
        raise ValueError(f"max-matches times max-files must be between 1 and {MAX_SAVED}")


def read_sitemaps(
    folder: Path, *, urls=(), hosts=(), snapshots=(), terms=(), timeout=10,
    max_files=4, max_matches=MAX_MATCHES, resume=False,
) -> Research:
    """Inspect only supplied files and publisher-declared same-host maps within a budget."""
    _limits(max_files, max_matches)
    if not 1 <= len(hosts) + len(urls) + len(snapshots) <= 8 or not 1 <= timeout <= 30:
        raise ValueError("sitemaps needs 1–8 sources and a 1–30 second timeout")
    if resume and (not hosts or urls or snapshots or terms):
        raise ValueError("resume needs only explicit hosts and the existing report's terms")
    if len(urls) + len(snapshots) > max_files:
        raise ValueError("increase max-files to cover all supplied maps")
    hosts = [trusted_host(h) for h in hosts]
    urls = [map_url(u) for u in urls]
    local = [(map_url(u), Path(path)) for u, path in snapshots]
    if any(len(set(rows)) != len(rows) for rows in (hosts, urls, local)):
        raise ValueError("supply each host, URL or snapshot only once")
    if any(not path.is_file() for _, path in local):
        raise ValueError("a sitemap file is missing or is not a regular file")
    doc = load(folder)
    chosen = set(hosts) | {urlsplit(u).hostname for u in urls}
    client = PublisherSession(doc.audit, chosen, timeout)
    if resume:
        queue = [item for item in pending(doc.audit) if urlsplit(item[0]).hostname in chosen]
        if not queue:
            raise ValueError("no pending sitemaps for those exact hosts")
        if all(urlsplit(item[0]).hostname in client.stopped for item in queue):
            raise ValueError("pending sitemap hosts are stopped. Check the report's access limits")
        return _collect(doc, client, [], [], queue, max_files, max_matches, resume=True)
    selected, excess = keywords(doc.audit, terms)
    checks = [_discover(client, host, selected, excess) for host in hosts]
    inputs = [("file", u, path, selected, excess) for u, path in local]
    inputs.extend(("url", u, None, selected, excess) for u in urls)
    queue = [(u, selected, excess, r["url"]) for r in checks for u in r["roots"]]
    return _collect(doc, client, checks, inputs, queue, max_files, max_matches)


def visit_publishers(doc, client, hosts, terms, files):
    """Discover locations on new hosts and continue only matching online map queues."""
    if not files:
        return doc
    _limits(files, MAX_MATCHES)
    selected, excess = keywords(doc.audit, terms)
    checked = {key(c["url"], c["terms"]) for c in doc.audit.get("sitemap_checks", [])}
    checks = [
        _discover(client, host, selected, excess) for host in hosts
        if key("https://" + host + "/robots.txt", selected) not in checked
    ]
    queue = [
        row for row in pending(doc.audit)
        if urlsplit(row[0]).hostname in hosts and key(row[0], row[1]) == key(row[0], selected)
    ]
    queue.extend((url, selected, excess, row["url"]) for row in checks for url in row["roots"])
    if not checks and not any(urlsplit(row[0]).hostname not in client.stopped for row in queue):
        return doc
    return _collect(doc, client, checks, [], queue, files, MAX_MATCHES, resume=True)


def from_snapshots(doc: Research, snapshots, *, terms=(), max_matches=MAX_MATCHES):
    """Offline API. Even a sitemap index cannot initiate a request here."""
    if not 1 <= len(snapshots) <= 4:
        raise ValueError("supply 1–4 sitemap snapshots")
    _limits(len(snapshots), max_matches)
    selected, excess = keywords(doc.audit, terms)
    inputs = [("snapshot", map_url(url), data, selected, excess) for url, data in snapshots]
    if any(not isinstance(data, bytes) for _, _, data, _, _ in inputs):
        raise ValueError("supply sitemap snapshots as bytes")
    if len({(url, data) for _, url, data, _, _ in inputs}) != len(inputs):
        raise ValueError("supply each sitemap snapshot only once")
    return _collect(deepcopy(doc), None, [], inputs, [], len(inputs), max_matches)


def _collect(doc, client, checks, inputs, queue, files, matches, resume=False):
    cfg = settings(**doc.audit["settings"])
    previous = doc.audit.get("sitemaps", [])
    room = MAX_LINES - supplementary_count(doc.hits)
    maps, hits = [], []
    buckets = defaultdict(deque)
    seen = {
        key(row["url"], row["terms"]) for row in previous
        if resume and row["input"] not in ("file", "snapshot")
    }
    seen.update(key(url, terms) for kind, url, _, terms, _ in inputs if kind == "url")

    def schedule(url, terms, excess, parent):
        token = key(url, terms)
        if token in seen:
            return
        host = urlsplit(parent).hostname
        if host not in client.hosts or allowed_map(url, {host}) != url:
            raise ValueError("inconsistent child sitemap host")
        seen.add(token)
        buckets[host].append((url, terms, excess, parent))

    def process(kind, url, value, terms, excess, parent=""):
        log = {
            "id": "M" + str(len(previous) + len(maps) + 1), "url": url, "input": kind,
            "terms": terms, "omitted_terms": excess, "checked_at": utc(),
            "status": "error", "items": [], "children": [], "max_matches": matches,
            **({"parent": parent} if parent else {}),
        }
        maps.append(log)
        try:
            if kind == "file":
                with value.open("rb") as stream:
                    data = stream.read(MAX_BYTES + 1)
            elif kind == "snapshot":
                data = value
            else:
                data = client.get(url, XML_TYPES, MAX_BYTES, discovery=True, sitemap=True)
            hits.extend(_inspect(log, data, cfg, room - len(hits)))
            for child in children(log):
                schedule(child, terms, excess, url)
        except FetchError as exc:
            _failed(log, exc)
        except OSError:
            log["reason"] = "file_unavailable"

    # Serve explicit requests first, then rotate hosts so one large index
    # cannot exhaust the whole discovery budget.
    for item in inputs:
        process(*item)
    for item in queue:
        schedule(*item)
    # With a one-file budget per continuation, starting over at the first
    # declared host each time could starve every other host indefinitely.
    last = {
        urlsplit(r["url"]).hostname: i for i, r in enumerate(previous)
        if resume and r["input"] not in ("file", "snapshot")
    }
    order = sorted(buckets, key=lambda h: last.get(h, -1))
    while len(maps) < files:
        active = [h for h in order if buckets[h] and h not in client.stopped]
        if not active:
            break
        for host in active:
            url, terms, excess, parent = buckets[host].popleft()
            kind = "declared" if urlsplit(parent).path == "/robots.txt" else "child"
            process(kind, url, None, terms, excess, parent)
            if len(maps) >= files:
                break
    updated = {
        **doc.audit, "sitemaps": [*previous, *maps],
        "sitemap_checks": [*doc.audit.get("sitemap_checks", []), *checks],
        "sitemaps_at": utc(),
    }
    additional_batch(updated, hits, [*maps, *checks], "sitemaps", updated["sitemaps_at"])
    return assemble(cfg, updated, [*doc.hits, *hits])
