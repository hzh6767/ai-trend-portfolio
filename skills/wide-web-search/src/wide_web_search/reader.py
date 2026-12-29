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
from collections import Counter
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from .analysis import assemble
from .batches import additional_batch
from .catalog import settings
from .details import phrase
from .exchange import MAX_LINES, load, supplementary_count
from .headline_index import select as select_headline
from .link_reads import match_term, matches_term, stopped_hosts
from .model import RequestSpec, clean, short_id, term_key, unique, utc
from .offsets import TextOffsets
from .publisher_text import decode
from .sitemap_index import select as select_sitemap
from .transport import AGENT, FetchError, NoFollowHTML, fetch, publisher_restricts_excerpts
from .urls import allowed_map, allowed_path, allowed_pdf, domain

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
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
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
    "caption",
    "table",
    *HEADINGS,
}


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
        self.row_depth = 0
        self.matched_terms = set()
        self.excerpted_terms = set()

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "input" and (attr.get("type") or "").lower() == "password":
            self.auth_wall = True
        # Honor page-level publication restrictions even in ignored containers.
        if tag == "meta":
            name = (attr.get("property") or attr.get("name") or attr.get("itemprop") or "").lower()
            content = attr.get("content") or ""
            if name in ("robots", "widewebsearch") and publisher_restricts_excerpts(content):
                self.robo_blocked = True
            if not self.ignore and name in ("article:published_time", "datepublished", "datepub"):
                with contextlib.suppress(ValueError):
                    self.published = date.fromisoformat(content[:10]).isoformat()
        if self.ignore:
            if tag == self.ignore[-1]:
                self.ignore.append(tag)
            return
        hidden = (
            "hidden" in attr
            or (attr.get("aria-hidden") or "").strip().lower() == "true"
            or re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                         attr.get("style") or "", re.I)
        )
        if hidden or tag in SKIP:
            if tag not in VOID:
                self.ignore.append(tag)
            return
        if tag == "title":
            self.title_open = True
        if tag in ("td", "th"):
            self.current.append(None)
            return
        if self.row_depth and tag in BLOCKS and tag != "tr":
            self.current.append(" ")
            return
        if tag == "tr":
            self.flush()
            self.row_depth += 1
            return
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
        if tag in ("td", "th"):
            self.current.append(None)
            return
        if self.row_depth and tag in BLOCKS and tag != "tr":
            self.current.append(" ")
            return
        if tag == "tr":
            self.flush()
            self.row_depth = max(0, self.row_depth - 1)
            return
        if tag in BLOCKS:
            self.flush()
        if tag in ("main", "article"):
            self.content_depth = max(0, self.content_depth - 1)
        if tag in HEADINGS:
            self.heading = ""

    def flush(self):
        # A tab marks a cell boundary. A space could turn separate cells such
        # as "1" and "935.3" into the grouped decimal "1 935.3".
        cells = []
        parts = []
        for value in self.current:
            if value is None:
                if parts:
                    cells.append("".join(parts))
                    parts = []
            else:
                parts.append(value)
        if parts:
            cells.append("".join(parts))
        self.current = []
        cleaned = (clean(raw, max(32000, len(raw))) for raw in cells)
        text = "\t".join(part for part in cleaned if part)
        if not text:
            return
        # Short units can be the entire answer, e.g. a date in a heading, an
        # identifier in a list or the value and unit in a single table row.
        label = "table row" if self.row_depth else "heading" if self.heading else "paragraph"
        section = "" if self.heading else self.head
        self.sections.append((self.content_depth > 0, section, text, label))
        if self.heading:
            self.head = clean(text, 140)

    def passages(self, terms):
        self.flush()
        if self.auth_wall:
            raise FetchError("login_form")
        if self.robo_blocked:
            raise FetchError("publisher_restriction")
        patterns = {term_key(q): phrase(q) for q in terms if term_key(q)}
        candidates = []
        seen, excerpts = set(), set()
        # Prefer the article body when identical words occur twice. Keep
        # separate leads in a byline or abstract outside the main element.
        blocks = sorted(enumerate(self.sections, 1), key=lambda pair: not pair[1][0])
        for n, (_, section, text, label) in blocks:
            norm = term_key(text)
            if norm in seen:
                continue
            seen.add(norm)
            offsets = None
            for pattern in patterns.values():
                match = pattern.search(norm)
                if not match:
                    continue
                if offsets is None:
                    offsets = TextOffsets(text, norm)
                at = offsets.visible(match.start())
                end = offsets.visible(match.end())
                start, passage = excerpt(text, at, end - at)
                folded = term_key(passage)
                if folded in excerpts or not pattern.search(folded):
                    continue
                excerpts.add(folded)
                matched = {q for q, p in patterns.items() if p.search(folded)}
                locator = (section + " · " if section else "") + f"{label} {n}"
                if len(text) > 300:
                    locator += f" · characters {start + 1}–{start + len(passage)}"
                candidates.append((matched, n, passage, locator))
        # Spend the three excerpt slots on different terms where possible.
        # Keep remaining candidates for an accurate matching-paragraph count.
        ordered = []
        covered = set()
        for _ in range(min(3, len(candidates))):
            best = max(
                candidates,
                key=lambda item: (
                    len(item[0] - covered),
                    self.sections[item[1] - 1][0],
                    len(item[0]),
                    self.sections[item[1] - 1][3] != "heading",
                    -item[1],
                ),
            )
            candidates.remove(best)
            covered.update(best[0])
            ordered.append(best)
        self.matched_terms = {key for item in ordered + candidates for key in item[0]}
        self.excerpted_terms = covered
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
    sitemaps = []
    for line in lines:
        key, separator, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "sitemap" and separator:
            # RobotFileParser can unquote declarations, turning %2F into a
            # path separator or %23 into a fragment. Keep the advertised URL.
            sitemaps.append(value)
        elif key == "user-agent":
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
    return rules, delay, extras, sitemaps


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


class PublisherSession:
    """Share publisher rules and pacing across requests on explicitly chosen hosts."""

    def __init__(self, audit, hosts, timeout):
        self.hosts = frozenset(hosts)
        self.timeout = timeout
        self.access = {}
        self.available = {}
        self.policy_checks = set()
        self.content_requests = Counter()
        self.stopped = stopped_hosts(audit) & self.hosts

    def _rules(self, host):
        if host not in self.hosts:
            raise ValueError("An explicitly chosen publisher host is required")
        if host in self.stopped:
            raise FetchError("host_stopped", stop=True)
        if host not in self.access:
            try:
                self.policy_checks.add(host)
                self.access[host] = rules_for(host, self.timeout)
                self.available[host] = time.monotonic() + self.access[host][1]
            except FetchError as exc:
                self.stopped.add(host)
                raise FetchError("host_stopped/" + exc.reason, stop=True, delay=exc.delay) from exc
        return self.access[host]

    def sitemap_urls(self, host):
        """Read only sitemap declarations from the same cached robots policy."""
        _, _, _, sitemaps = self._rules(host)
        return sitemaps

    def get(self, url, types, size, *, discovery=False, sitemap=False, pdf=False):
        if pdf and (types != ("application/pdf",) or discovery or sitemap):
            raise ValueError("PDF reads require an explicit PDF media type")
        eligible = allowed_pdf if pdf else (allowed_map if sitemap else allowed_path)
        if not url or eligible(url, self.hosts) != url:
            raise ValueError("A trusted public HTTPS path is required")
        host = urlsplit(url).hostname
        try:
            rules, delay, extras, _ = self._rules(host)
            if not rules.can_fetch(AGENT, url) or any(
                wildcard(rule, urlsplit(url).path) for rule in extras
            ):
                raise FetchError("robots_denied")
            if delay > 10:
                raise FetchError("publisher_crawl_delay", stop=True)
            time.sleep(max(0, self.available[host] - time.monotonic()))
            public_dns(host)
            self.content_requests[host] += 1
            try:
                return fetch(
                    RequestSpec(url), self.timeout, types=types, size=size, discovery=discovery,
                )
            finally:
                self.available[host] = time.monotonic() + delay
        except FetchError as exc:
            if exc.stop or exc.delay:
                self.stopped.add(host)
            raise


def read_pages(folder: Path, hosts: list[str], *, limit=5, terms=(), timeout=10,
               headline="", sitemap="", matched_term=""):
    """Fetch only eligible indexed URLs on the user's exact list of trusted publishers."""
    if not 1 <= len(hosts) <= 8 or not 1 <= limit <= 20 or not 1 <= timeout <= 30:
        raise ValueError("read accepts 1–8 trusted hosts, 1–20 pages and a 1–30 second timeout")
    if len(terms) > 12 or any(not clean(t) or len(t) > 120 for t in terms):
        raise ValueError("supply up to 12 matching terms of 1–120 characters")
    chosen = {trusted_host(h) for h in hosts}
    doc = load(folder)
    selected = None
    defaults = [x["text"] for x in doc.audit["terms"] + doc.audit["details"]]
    if matched_term and not (headline or sitemap):
        raise ValueError("choose a publisher list or sitemap before filtering label terms")
    if headline and sitemap:
        raise ValueError("choose a single publisher list or sitemap")
    if headline or sitemap:
        logs = doc.audit.get("sitemaps" if sitemap else "headlines", [])
        ref, position = select_sitemap(logs, sitemap) if sitemap else select_headline(logs, headline)
        log = next(x for x in logs if x["ref"] == ref)
        chosen_term = match_term(logs, ref, matched_term)
        selected = {
            row["result_id"] for row in log["items"]
            if row["status"] == "candidate" and (not position or row["rank"] == position)
            and matches_term(row, chosen_term)
        }
        if not selected:
            kind = "sitemap" if sitemap else "headline"
            raise ValueError(f"no eligible article links at that {kind} position")
        defaults = [chosen_term] if chosen_term else log["terms"]
    keywords = unique([clean(t) for t in terms] or defaults)
    queue = page_queue(doc, chosen, keywords, selected=selected)
    client = PublisherSession(doc.audit, chosen, timeout)
    if not any(urlsplit(url).hostname not in client.stopped for url in queue):
        if client.stopped:
            raise ValueError("no unread pages on active hosts. Check host stops in the reading log")
        raise ValueError(
            "no unread eligible HTTPS result URLs for these terms and exact hosts. Check the reading log, www prefixes, query strings and file types"
        )
    scope = {
        **({"headline": headline} if headline else {}),
        **({"sitemap": sitemap} if sitemap else {}),
        **({"matched_term": chosen_term} if matched_term else {}),
    }
    return collect_pages(doc, client, keywords, queue, limit, scope)


def page_queue(doc, chosen, keywords, *, selected=None):
    """Deduplicate eligible request paths while keeping the best original result."""
    # An attempted page must not occupy the first slot of every continuation
    # just because it yielded no excerpt. Compare the term set across invocations.
    fingerprint = {term_key(t) for t in keywords}
    prior = doc.audit.get("reads", [])
    done = {
        r["url"]
        for r in prior
        if r.get("status") in ("read", "no_matching_text", "error")
        and {term_key(t) for t in r.get("terms", [])} == fingerprint
    }
    queue = {}
    for row in doc.results:
        if selected is not None and row["id"] not in selected:
            continue
        url = allowed_path(row["url"], chosen)
        if url and url not in done:
            queue.setdefault(url, row)
    return queue


def collect_pages(doc, client, keywords, queue, limit, scope, *, order=None):
    """Read a bounded selection. Count all deferred and pending paths in the scope."""
    cfg = settings(**doc.audit["settings"])
    prior = doc.audit.get("reads", [])
    stopped = client.stopped
    deferred = {url for url in queue if urlsplit(url).hostname in stopped}
    if supplementary_count(doc.hits) + min(len(queue) - len(deferred), limit) * 3 > MAX_LINES:
        raise ValueError("too many supplementary records")
    hits = list(doc.hits)
    reads = list(prior)
    attempted = set()
    sequence = ((url, {}) for url in queue) if order is None else order
    for url, context in sequence:
        if len(attempted) >= limit:
            break
        host = urlsplit(url).hostname
        if host in stopped:
            deferred.add(url)
            continue
        row = queue[url]
        attempted.add(url)
        record = {**context, "url": url, "status": "error", "excerpts": 0, "terms": keywords, "started": utc()}
        reads.append(record)
        try:
            data = client.get(
                url, ("text/html", "application/xhtml+xml"), size=2 * 1024 * 1024,
            )
            article = Article()
            try:
                text, record["encoding"] = decode(data, html=True, allow_replacements=True)
            except UnicodeError as exc:
                raise FetchError("unsupported_encoding") from exc
            article.feed(text)
            article.close()
            snippets = article.passages(keywords)
            if not isinstance(data, NoFollowHTML) and ".pdf" in text.lower():
                from .pdf_links import attachments

                patterns = {t: phrase(t) for t in keywords}
                record.update(attachments(text, url, patterns, generic=bool(snippets)))
            matched = {snippet[1] for snippet in snippets}
            retained = {snippet[1] for snippet in snippets[:3]}
            record.update(
                status="read" if snippets else "no_matching_text",
                matched_paragraphs=len(matched),
                omitted_paragraphs=len(matched - retained),
                matched_terms=[t for t in keywords if term_key(t) in article.matched_terms],
                unquoted_terms=[
                    t for t in keywords
                    if term_key(t) in article.matched_terms - article.excerpted_terms
                ],
                sha256=hashlib.sha256(data).hexdigest(),
                fetched_at=utc(),
            )
            for _, _, passage, locator in snippets[:3]:
                hits.append(
                    {
                        "url": row["url"],
                        # A search title or list caption may say things the page never said.
                        # A URL supplies display text without adding a searchable title.
                        "title": clean(article.title, 500) or row["url"],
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
            if host in stopped:
                record["host_stopped"] = True
                if exc.delay:
                    record["retry_after_seconds"] = exc.delay
        except (ValueError, AssertionError, RecursionError):
            record["reason"] = "unreadable_html"
    for url in queue.keys() - attempted:
        if urlsplit(url).hostname in stopped:
            deferred.add(url)
    updated = {
        **doc.audit,
        "reads": reads,
        "read_at": utc(),
        "read_scope": {
            **scope,
            "hosts": sorted(client.hosts),
            "eligible": len(queue),
            "attempted": len(attempted),
            "pending": len(queue.keys() - attempted - deferred),
            "deferred": len(deferred),
            "stopped_hosts": sorted(stopped),
        },
    }
    if attempted:
        additional_batch(updated, hits[len(doc.hits):], reads[len(prior):], "read", updated["read_at"])
    return assemble(cfg, updated, hits)
