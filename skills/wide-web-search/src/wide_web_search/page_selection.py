"""Budget public page reads across selected publishers and matching discovery routes."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .details import phrase
from .model import term_key
from .urls import allowed_path


@dataclass
class Signal:
    rank: int
    terms: set[str] = field(default_factory=set)
    channels: set[str] = field(default_factory=set)


def content_queue(doc, candidates, hosts):
    """Do not spend an article slot on a file or homepage used for discovery."""
    reserved = {
        row["url"]
        for kind in ("publisher_checks", "sitemap_checks", "sitemaps", "feeds")
        for row in doc.audit.get(kind, []) if row.get("url")
    }
    for row in doc.audit.get("publisher_checks", []):
        reserved.update(row["candidates"])
    for row in doc.audit.get("sitemap_checks", []):
        reserved.update(row["roots"])
    for row in doc.audit.get("sitemaps", []):
        # A rejected off-host entry cannot reserve another publisher's article.
        reserved.update(c["url"] for c in row.get("children", []) if c["status"] == "child")
    # The policy file is checked separately and never supplies an excerpt.
    reserved.update("https://" + host + "/robots.txt" for host in hosts)
    return {url: row for url, row in candidates.items() if url not in reserved}


def signals(doc, hosts, queue, terms):
    """Rank from observed labels and text. Never count query text as a match."""
    rows = {url: Signal(item["position"]) for url, item in queue.items()}
    patterns = {term_key(t): phrase(t) for t in terms}
    # Resolve observations through the same canonical URLs as page_queue.
    # Raw tracking links can otherwise lose the only matching lead. Multiple
    # fragment IDs can also share one eligible request path.
    by_hit = {}
    for result in doc.results:
        url = allowed_path(result["url"], hosts)
        if url in rows:
            for index in result["hits"]:
                by_hit[index] = rows[url]
    # Hit previews are intentionally short. An alternate slug, caption or
    # another section of an entry can be the only exact match for the topic.
    for group in ("headlines", "sitemaps", "feeds"):
        for log in doc.audit.get(group, []):
            for entry in log["items"]:
                ids = entry.get("hit_ids")
                signal = by_hit.get(ids[0] if ids else entry.get("hit_id"))
                if signal:
                    signal.terms.update(map(term_key, entry["matched"]))
    for index, signal in by_hit.items():
        hit = doc.hits[index - 1]
        source = next((name for name in ("feed", "headline", "sitemap") if hit.get(name)), "")
        if source:
            signal.channels.add(source)
            signal.terms.update(term_key(t) for t in hit[source].get("terms", []))
        else:
            signal.channels.add("result")
        # The match may be in an alternate caption or a decoded URL slug.
        # Check visible text too, as the caller can change search terms.
        if not patterns.keys() - signal.terms:
            continue
        for name in ("title", "snippet", "quote"):
            value = hit.get(name)
            if not value or value == hit["url"]:
                continue
            text = term_key(value)
            for key, pattern in patterns.items():
                if key not in signal.terms and pattern.search(text):
                    signal.terms.add(key)
    for signal in rows.values():
        signal.terms.intersection_update(patterns)
    return rows


def choose(doc, client, found, terms, limit):
    """Yield paths lazily so a host that stops never consumes the next read slot."""
    if limit == 0 or not found:
        return
    buckets = defaultdict(dict)
    channels = defaultdict(Counter)
    tried = defaultdict(set)
    last = {}
    for url, item in found.items():
        buckets[urlsplit(url).hostname][url] = item
    fingerprint = {term_key(t) for t in terms}
    for i, record in enumerate(doc.audit.get("reads", [])):
        if {term_key(t) for t in record.get("terms", [])} != fingerprint:
            continue
        host = urlsplit(record["url"]).hostname
        last[host] = i
        channels[host].update(record.get("discovery_channels", []))
        tried[host].update(map(term_key, record.get("target_terms", [])))
    order = sorted(buckets, key=lambda h: last.get(h, -1))
    used = 0
    while used < limit:
        progressed = False
        for host in order:
            options = buckets[host]
            if not options or host in client.stopped:
                continue
            url = max(options, key=lambda u: priority(options[u], channels[host], tried[host]))
            signal = options.pop(url)
            context = {
                "discovery_channels": sorted(signal.channels),
                "target_terms": [t for t in terms if term_key(t) in signal.terms],
            }
            channels[host].update(signal.channels)
            tried[host].update(signal.terms)
            used += 1
            progressed = True
            yield url, context
            if used >= limit:
                return
        if not progressed:
            return


def priority(signal, channels, tried):
    """Start with topical leads, then diversify names and discovery channels."""
    return (
        bool(signal.terms),
        len(signal.terms - tried),
        -min((channels[c] for c in signal.channels), default=0),
        len(signal.terms),
        len(signal.channels),
        -signal.rank,
    )
