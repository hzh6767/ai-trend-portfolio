"""Opt-in reading of public HTML on publisher hosts explicitly chosen in the CLI.

This module has no MCP entry point. It never follows new links, sends credentials,
or turns a search result into a new permission to access a different host.
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import re
import socket
import time
import unicodedata
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from .analysis import assemble
from .catalog import settings
from .details import phrase
from .exchange import MAX_LINES, load
from .model import RequestSpec, clean, short_id, term_key, unique, utc
from .transport import AGENT, FetchError, fetch, publisher_restricts_excerpts
from .urls import domain, safe_url

SKIP = {
    "script",
    "style",
    "noscript",
    "svg",
    "canvas",
    "form",
    "template",
    "iframe",
    "nav",
    "footer",
    "aside",
    "button",
    "dialog",
    "select",
}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCKS = {
    "p",
    "li",
    "br",
    "div",
    "article",
    "section",
    "main",
    "blockquote",
    "tr",
    "dd",
    "dt",
    "pre",
    "figcaption",
    *HEADINGS,
}


def visible_offset(text: str, normalized: str, offset: int) -> int:
    """Locate a folded match in the original text, including length-changing folds."""
    if len(text) == len(normalized):
        return offset
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        size = len(unicodedata.normalize("NFKC", text[:mid]).casefold())
        if size > offset:
            high = mid - 1
        else:
            low = mid
    return low


def excerpt(text, at, length):
    """A single continuous selection of up to 300 characters, including the term."""
    start = max(0, min(at - min(65, max(0, 300 - length)), len(text) - 300))
    if start > 0 and not text[start - 1].isspace():
        boundary = text.find(" ", start, min(start + 32, at))
        if boundary != -1:
            start = boundary + 1
    end = min(start + 300, len(text))
    if end < len(text) and not text[end].isspace():
        boundary = text.rfind(" ", max(start + 210, at + length), end)
        if boundary != -1:
            end = boundary
    while start < end and text[start].isspace():
        start += 1
    return start, text[start:end].rstrip()


class Article(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.head = ""
        self.current = []
        self.sections = []
        self.ignore = []
        self.heading = ""
        self.published = ""
        self.robo_blocked = False
        self.auth_wall = False
        self.title_open = False
        self.content_depth = 0

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "input" and (attr.get("type") or "").lower() == "password":
            self.auth_wall = True
        if tag in SKIP:
            self.ignore.append(tag)
        if self.ignore:
            return
        if tag == "meta":
            name = (attr.get("property") or attr.get("name") or attr.get("itemprop") or "").lower()
            content = attr.get("content") or ""
            if name in ("robots", "widewebsearch") and publisher_restricts_excerpts(content):
                self.robo_blocked = True
            if name in ("article:published_time", "datepublished", "datepub"):
                with contextlib.suppress(ValueError):
                    self.published = date.fromisoformat(content[:10]).isoformat()
        if tag == "title":
            self.title_open = True
        if tag in BLOCKS:
            self.flush()
        if tag in ("main", "article"):
            self.content_depth += 1
        if tag in HEADINGS:
            self.heading = tag

    def handle_data(self, data):
        if self.ignore:
            return
        if self.title_open:
            self.title += data
        else:
            self.current.append(data)

    def handle_endtag(self, tag):
        if self.ignore:
            if tag == self.ignore[-1]:
                self.ignore.pop()
            return
        if tag == "title":
            self.title_open = False
        if tag in BLOCKS:
            self.flush()
        if tag in ("main", "article"):
            self.content_depth = max(0, self.content_depth - 1)
        if tag in HEADINGS:
            self.heading = ""

    def flush(self):
        raw = "".join(self.current)
        text = clean(raw, max(32000, len(raw)))
        self.current = []
        if self.heading and text:
            self.head = clean(text, 140)
        elif len(text) >= 24 or (len(text) >= 12 and not text.isascii()):
            self.sections.append((self.content_depth > 0, self.head, text))

    def passages(self, terms):
        self.flush()
        if self.auth_wall:
            raise FetchError("login_form")
        if self.robo_blocked:
            raise FetchError("publisher_restriction")
        preferred = any(in_body for in_body, _, _ in self.sections)
        patterns = {term_key(q): phrase(q) for q in terms if term_key(q)}
        candidates = []
        seen, excerpts = set(), set()
        for n, (in_body, section, text) in enumerate(self.sections, 1):
            if preferred and not in_body:
                continue
            norm = term_key(text)
            if norm in seen:
                continue
            seen.add(norm)
            for pattern in patterns.values():
                match = pattern.search(norm)
                if not match:
                    continue
                at = visible_offset(text, norm, match.start())
                end = visible_offset(text, norm, match.end())
                start, passage = excerpt(text, at, end - at)
                folded = term_key(passage)
                if folded in excerpts or not pattern.search(folded):
                    continue
                excerpts.add(folded)
                matched = {q for q, p in patterns.items() if p.search(folded)}
                locator = (section + " · " if section else "") + f"paragraph {n}"
                if len(text) > 300:
                    locator += f" · characters {start + 1}–{start + len(passage)}"
                candidates.append((matched, n, passage, locator))
        # Spend the three excerpt slots on different terms where possible.
        # Keep remaining candidates for an accurate matching-paragraph count.
        ordered = []
        covered = set()
        for _ in range(min(3, len(candidates))):
            best = max(
                candidates, key=lambda item: (len(item[0] - covered), len(item[0]), -item[1])
            )
            candidates.remove(best)
            covered.update(best[0])
            ordered.append(best)
        return [(len(keys), n, text, where) for keys, n, text, where in ordered + candidates]


def trusted_host(value):
    host = domain(value)
    if not host or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", host):
        raise ValueError("use a trusted, exact public hostname without scheme, port or path")
    return host


def public_dns(host):
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        if not addresses:
            raise FetchError("dns_unavailable")
        for record in addresses:
            address = ipaddress.ip_address(record[4][0])
            if not address.is_global or address.is_multicast:
                raise FetchError("non_public_address", stop=True)
    except (OSError, ValueError) as exc:
        raise FetchError("dns_unavailable") from exc


def allowed_path(url: str, hosts: set[str]) -> str:
    link = safe_url(url)
    if not link:
        return ""
    parts = urlsplit(link)
    if parts.scheme != "https" or parts.netloc not in hosts or parts.query:
        return ""
    if re.search(
        r"\.(pdf|zip|gz|mp[34]|jpe?g|webp|gif|png|svg|exe|dmg|csv|docx?)$", parts.path, re.I
    ):
        return ""
    return urlunsplit(
        ("https", parts.netloc, quote(parts.path, safe="/%-._~!$&'()*+,;=:@"), "", "")
    )


def rules_for(host, timeout):
    public_dns(host)
    endpoint = "https://" + host + "/robots.txt"
    rules = RobotFileParser(endpoint)
    try:
        data = fetch(RequestSpec(endpoint), timeout, types=("text/plain",), size=512 * 1024)
    except FetchError as exc:
        if exc.reason != "http_404":
            raise
        data = b""
    lines = data.decode("utf-8-sig", errors="replace").splitlines()
    rules.parse(lines)
    delay = max(1.5, rules.crawl_delay(AGENT) or 0)
    rate = rules.request_rate(AGENT)
    if rate:
        delay = max(delay, rate.seconds / max(1, rate.requests))
    # urllib.robotparser handles prefix rules. Conservatively respect wildcard
    # disallows as well without executing provider-supplied regular expressions.
    agent = False
    in_rules = False
    extras = []
    for line in lines:
        key, _, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules:
                agent = False
                in_rules = False
            agent |= value.lower() in ("*", "widewebsearch")
        elif key in ("allow", "disallow", "crawl-delay"):
            in_rules = True
            if agent and key == "crawl-delay" and re.fullmatch(r"\d+(?:\.\d+)?", value):
                delay = max(delay, float(value))
            if agent and key == "disallow" and value:
                extras.append(value)
    return rules, delay, extras


def wildcard(pattern, path):
    """Match a robots exclusion rule in linear scans without backtracking."""
    exact = pattern.endswith("$")
    parts = pattern.removesuffix("$").split("*")
    if not path.startswith(parts[0]):
        return False
    if len(parts) == 1:
        return not exact or path == parts[0]
    pos = len(parts[0])
    for part in parts[1:-1]:
        index = path.find(part, pos)
        if index < 0:
            return False
        pos = index + len(part)
    return path[pos:].endswith(parts[-1]) if exact else parts[-1] in path[pos:]


def read_pages(folder: Path, hosts: list[str], *, limit=5, terms=(), timeout=10):
    """Fetch only eligible indexed URLs on the user's exact list of trusted publishers."""
    if not 1 <= len(hosts) <= 8 or not 1 <= limit <= 20 or not 1 <= timeout <= 30:
        raise ValueError("read accepts 1–8 trusted hosts, 1–20 pages and a 1–30 second timeout")
    if len(terms) > 12 or any(not clean(t) or len(t) > 120 for t in terms):
        raise ValueError("supply up to 12 matching terms of 1–120 characters")
    chosen = {trusted_host(h) for h in hosts}
    doc = load(folder)
    cfg = settings(**doc.audit["settings"])
    keywords = unique(
        [clean(t) for t in terms] or [x["text"] for x in doc.audit["terms"] + doc.audit["details"]]
    )
    queue = {}
    done = {
        r["url"]
        for r in doc.audit.get("reads", [])
        if r.get("status") == "read" and r["terms"] == keywords
    }
    for row in doc.results:
        url = allowed_path(row["url"], chosen)
        if url and url not in done:
            queue.setdefault(url, row)
    if not queue:
        raise ValueError(
            "no unread eligible HTTPS result URLs for the exact host names. Check www prefixes, query strings and file types"
        )
    if len(doc.hits) + min(len(queue), limit) * 3 > MAX_LINES:
        raise ValueError("too many combined records")
    hits = list(doc.hits)
    reads = list(doc.audit.get("reads", []))
    access = {}
    available = {}
    for url, row in list(queue.items())[:limit]:
        host = urlsplit(url).hostname
        record = {"url": url, "status": "error", "excerpts": 0, "terms": keywords, "started": utc()}
        reads.append(record)
        try:
            if host not in access:
                try:
                    access[host] = rules_for(host, timeout)
                    available[host] = time.monotonic() + access[host][1]
                except FetchError as exc:
                    access[host] = exc.reason
            if isinstance(access[host], str):
                raise FetchError("host_stopped/" + access[host])
            rules, delay, extras = access[host]
            if not rules.can_fetch(AGENT, url) or any(
                wildcard(rule, urlsplit(url).path) for rule in extras
            ):
                raise FetchError("robots_denied")
            if delay > 10:
                raise FetchError("publisher_crawl_delay")
            time.sleep(max(0, available[host] - time.monotonic()))
            public_dns(host)
            try:
                data = fetch(
                    RequestSpec(url),
                    timeout,
                    types=("text/html", "application/xhtml+xml"),
                    size=2 * 1024 * 1024,
                )
            finally:
                available[host] = time.monotonic() + delay
            article = Article()
            text = data.decode("utf-8-sig", errors="replace")
            if text.count("\ufffd") > max(5, len(text) // 1000):
                raise FetchError("unsupported_encoding")
            article.feed(text)
            article.close()
            snippets = article.passages(keywords)
            record.update(
                status="read" if snippets else "no_matching_text",
                matched_paragraphs=len({snippet[1] for snippet in snippets}),
                sha256=hashlib.sha256(data).hexdigest(),
                fetched_at=utc(),
            )
            for _, _, passage, locator in snippets[:3]:
                hits.append(
                    {
                        "url": row["url"],
                        "title": clean(article.title, 500) or row["title"],
                        "query": cfg.topic,
                        "lang": cfg.languages[0],
                        "rank": row["position"],
                        "source": "page",
                        "category": "page",
                        "kind": "page_excerpt",
                        "snippet": passage,
                        "publisher": host,
                        "page": 1,
                        "task": "read/" + short_id(url),
                        "angle": "read",
                        "via": "",
                        "quote": passage,
                        "locator": locator,
                        "published": article.published,
                        "date_kind": "published",
                        "fetched_at": record["fetched_at"],
                    }
                )
                record["excerpts"] += 1
        except FetchError as exc:
            record["reason"] = exc.reason
            if exc.stop or exc.delay:
                access[host] = exc.reason
        except (ValueError, AssertionError, RecursionError):
            record["reason"] = "unreadable_html"
    return assemble(
        cfg,
        {
            **doc.audit,
            "reads": reads,
            "read_at": utc(),
            "read_scope": {
                "hosts": sorted(chosen),
                "eligible": len(queue),
                "pending": max(0, len(queue) - limit),
            },
        },
        hits,
    )
