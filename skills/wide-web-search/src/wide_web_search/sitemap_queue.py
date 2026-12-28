"""Reconstruct the unvisited sitemap frontier from publisher disclosures and checked files."""

from __future__ import annotations

from urllib.parse import urlsplit

from .model import term_key
from .urls import allowed_map


def key(url, terms):
    # Two searches of the same list can have different labels to resolve.
    return url, tuple(term_key(t) for t in terms)


def children(record):
    if record["input"] in ("file", "snapshot"):
        return
    for child in record.get("children", []):
        if child["status"] == "child":
            yield child["url"]


def pending(metadata):
    """Preserve file order and term sets. Never schedule a child of an offline snapshot."""
    maps = metadata.get("sitemaps", [])
    done = {
        key(record["url"], record["terms"])
        for record in maps if record["input"] not in ("file", "snapshot")
    }
    seen = set(done)
    for field in ("sitemap_checks", "sitemaps"):
        for record in metadata.get(field, []):
            host = urlsplit(record["url"]).hostname
            roots = record["roots"] if field == "sitemap_checks" else children(record)
            for url in roots:
                identity = key(url, record["terms"])
                if identity in seen:
                    continue
                if not url or allowed_map(url, {host}) != url:
                    raise ValueError("invalid advertised map location")
                seen.add(identity)
                yield url, record["terms"], record["omitted_terms"], record["url"]
