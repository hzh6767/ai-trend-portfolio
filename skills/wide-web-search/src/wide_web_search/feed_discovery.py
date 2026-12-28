"""Find same-host publisher feed links on a deliberately chosen public homepage."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .model import utc
from .publisher_text import decode
from .reader import VOID, allowed_path
from .syndication import HIDDEN, MAX_BYTES
from .transport import FetchError, publisher_restricts_excerpts
from .urls import safe_url

ALTERNATE = {"application/atom+xml", "application/rss+xml", "application/feed+json"}
PATH = re.compile(
    r"(?:^|/)(?:rss|atom|feeds?)(?:/?$|\.(?:xml|json)$|/[^/]+\.xml$)"
    r"|\.(?:rss|atom|rdf)/?$|(?:[-_.](?:rss|atom|feed))\.xml$",
    re.I,
)
MAX_PER_SITE = 2
MAX_CANDIDATES = 24


class FeedLinks(HTMLParser):
    """Read ordinary alternate links and visible feed anchors. No script execution."""

    def __init__(self, homepage):
        super().__init__(convert_charrefs=True)
        self.homepage = homepage
        self.base = None
        self.skip = []
        self.typed = []
        self.inferred = []
        self.excluded = 0
        self.restricted = False

    def handle_starttag(self, tag, attrs):
        attr = {k: v or "" for k, v in attrs}
        if tag == "meta" and attr.get("name", "").lower().strip() in ("robots", "widewebsearch"):
            rules = attr.get("content", "")
            if publisher_restricts_excerpts(rules) or re.search(r"\bnofollow\b", rules, re.I):
                self.restricted = True
        if tag == "input" and attr.get("type", "").lower() == "password":
            self.restricted = True
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.append(tag)
            return
        if tag in HIDDEN or "hidden" in attr or attr.get("aria-hidden", "").lower() == "true":
            if tag not in VOID:
                self.skip.append(tag)
            return
        href = attr.get("href", "").strip()
        if tag == "base" and self.base is None and href:
            try:
                self.base = safe_url(urljoin(self.homepage, href))
            except ValueError:
                self.base = ""
        if tag not in ("link", "a") or not href:
            return
        rel = attr.get("rel", "").lower().split()
        media = attr.get("type", "").partition(";")[0].lower().strip()
        typed = "alternate" in rel and media in ALTERNATE
        if not typed and not (tag == "a" and PATH.search(href.split("?", 1)[0].split("#", 1)[0])):
            return
        if "nofollow" in rel or "download" in attr or "?" in href or "#" in href:
            self.excluded += 1
            return
        (self.typed if typed else self.inferred).append(href)

    def handle_endtag(self, tag):
        if self.skip and tag == self.skip[-1]:
            self.skip.pop()

    def candidates(self):
        if self.restricted:
            raise FetchError("publisher_restriction")
        host = urlsplit(self.homepage).hostname
        known = set()
        links = []
        for href in [*self.typed, *self.inferred]:
            try:
                base = self.homepage if self.base is None else self.base
                full = urljoin(base, href)
                url = allowed_path(full, {host})
            except (ValueError, UnicodeError):
                url = ""
            if not url or url == self.homepage:
                self.excluded += 1
                continue
            if url not in known:
                known.add(url)
                if len(links) < MAX_CANDIDATES:
                    links.append(url)
        return links, len(known) - len(links)


def discover(client, hosts, supplied, capacity, *, capture=None):
    """Use one slot per publisher before looking for a second feed on any host."""
    checks, selected = [], []
    known = set(supplied)
    for host in hosts:
        url = "https://" + host + "/"
        record = {
            "url": url, "checked_at": utc(), "status": "error", "candidates": [],
            "selected": [], "excluded": 0, "omitted": 0,
        }
        checks.append(record)
        try:
            data = client.get(
                url, ("text/html", "application/xhtml+xml"), MAX_BYTES, discovery=True,
            )
            markup = FeedLinks(url)
            text, record["encoding"] = decode(data, html=True)
            markup.feed(text)
            markup.close()
            links, omitted = markup.candidates()
            if capture is not None:
                capture[url] = data
            record.update(
                status="found" if links else "none", candidates=links, omitted=omitted,
                excluded=markup.excluded,
            )
        except FetchError as exc:
            record["reason"] = exc.reason
            if exc.stop or exc.delay:
                record["host_stopped"] = True
            if exc.delay:
                record["retry_after_seconds"] = exc.delay
        except (ValueError, AssertionError, RecursionError):
            record["reason"] = "unreadable_html"
    for _ in range(MAX_PER_SITE):
        for row in checks:
            if len(selected) >= capacity:
                break
            next_url = next((u for u in row["candidates"] if u not in known), "")
            if next_url:
                known.add(next_url)
                selected.append(next_url)
                row["selected"].append(next_url)
    for row in checks:
        row["pending"] = [u for u in row["candidates"] if u not in known]
        row["already_supplied"] = [u for u in row["candidates"] if u in supplied]
    return checks, selected
