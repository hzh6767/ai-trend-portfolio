"""Inspect static links on one selected publisher page without opening destinations."""

from __future__ import annotations

import heapq
import re
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .model import clean, short_id, term_key
from .reader import BLOCKS, VOID, excerpt, visible_offset
from .syndication import HIDDEN, MAX_BYTES
from .transport import FetchError, publisher_restricts_excerpts
from .urls import allowed_path, canonical, safe_url

MAX_MATCHES = 500
MAX_SAVED = 20000
MAX_LABEL_PREVIEWS = 4
NAVIGATION = re.compile(
    r"(?:^|[\s_-])(?:(?:main|sub|global|top|side|mega|mobile|site)?(?:nav|navigation|menus?)|"
    r"navbar|menubar|dropdown-menu|sitemap|foot|footer|"
    r"breadcrumb|breadcrumbs|related|sidebar|links-list|hotlinks)(?:$|[\s_-])", re.I,
)
INVISIBLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I,
)
SKIP = HIDDEN | {"select", "form", "dialog", "button"}
MARGINS = {"nav", "aside", "footer", "menu"}
ROLES = {"navigation": "nav", "menu": "nav", "menubar": "nav", "complementary": "aside", "contentinfo": "footer"}


def _absolute(base, href):
    if not base or not href or len(href) > 4096:
        return ""
    try:
        return safe_url(urljoin(base, href))
    except (ValueError, UnicodeError):
        return ""


def _address(href, page, base):
    """Keep off-site links for review. Withhold query strings and unusable targets."""
    address = canonical(_absolute(base, href))
    if not address:
        return "", "unusable"
    parts = urlsplit(address)
    if parts.query:
        return "", "query"
    if address.partition("#")[0] == canonical(page).partition("#")[0]:
        return "", "same_page"
    host = urlsplit(page).hostname
    if parts.hostname != host:
        return address, "off_host"
    if parts.scheme != "https":
        return address, "http"
    target = allowed_path(address, {host})
    if not target:
        return address, "other_format"
    return address, "candidate"


def _label(fields, patterns):
    """Keep one link position even when its labels match different terms."""
    matched, shown, previews = {}, set(), []
    for field, raw in fields:
        label = clean(raw, MAX_BYTES)
        if not label:
            continue
        folded = term_key(label)
        matches = {t: m for t, p in patterns.items() if t not in shown and (m := p.search(folded))}
        matched.update(matches)
        for term, match in sorted(matches.items(), key=lambda pair: pair[1].start()):
            if len(previews) >= MAX_LABEL_PREVIEWS:
                break
            if term in shown:
                continue
            position, text = 0, label
            if len(label) > 500:
                start = visible_offset(label, folded, match.start())
                length = visible_offset(label, folded, match.end()) - start
                position, text = excerpt(label, start, length)
            preview = term_key(text)
            terms = [t for t in matches if t not in shown and patterns[t].search(preview)]
            shown.update(terms)
            previews.append({
                "title": text, "field": field, "terms": terms,
                "start": position, "length": len(label),
            })
        if len(shown) == len(patterns):
            break
    if previews:
        primary = previews[0]
        return {
            **primary, "matched": list(matched),
            "not_shown": [term for term in matched if term not in shown],
            **({"other_labels": previews[1:]} if len(previews) > 1 else {}),
        }


class HeadlineParser(HTMLParser):
    """Inspect anchor labels. Preserve the original anchor index, including skipped links."""

    def __init__(self, page, patterns, max_matches=MAX_MATCHES, *, base=None):
        super().__init__(convert_charrefs=True)
        self.page = page
        self.patterns = patterns
        self.base = base
        self.late_base = False
        self.max_matches = max_matches
        self.status_counts = Counter()
        self.candidates = set()
        self.total = 0
        self.examined = 0
        self.matches = 0
        self.skipped = Counter()
        self.region = "body"
        self.hidden = False
        self.stack = []
        self.current = None
        self.rows = []
        self.restricted = False

    def handle_starttag(self, tag, attrs):
        attr = {k: v or "" for k, v in attrs}
        if tag == "meta" and attr.get("name", "").strip().lower() in ("robots", "widewebsearch"):
            policy = attr.get("content", "")
            if publisher_restricts_excerpts(policy) or re.search(r"\bnofollow\b", policy, re.I):
                self.restricted = True
        if tag == "input" and attr.get("type", "").lower().strip() == "password":
            self.restricted = True
        if tag == "a":
            self._finish()
        if tag in BLOCKS:
            self.handle_data(" ")
        hidden = self.hidden or bool(
            tag in SKIP or "hidden" in attr or attr.get("aria-hidden", "").strip().lower() == "true"
            or INVISIBLE.search(attr.get("style", ""))
        )
        region = self.region
        if region == "body":
            if tag in MARGINS:
                region = tag
            elif attr.get("role", "").lower().strip() in ROLES:
                region = ROLES[attr["role"].lower().strip()]
            elif NAVIGATION.search(attr.get("class", "") + " " + attr.get("id", "")):
                region = "nav"
        if tag not in VOID:
            if hidden != self.hidden or region != self.region or any(tag == s[0] for s in self.stack):
                if len(self.stack) >= 128:
                    raise FetchError("deep_markup")
                self.stack.append((tag, self.hidden, self.region))
            self.hidden, self.region = hidden, region
        if tag == "a" and "href" in attr:
            self.total += 1
            rel = attr.get("rel", "").lower().split()
            if hidden:
                self.skipped["hidden"] += 1
            elif "nofollow" in rel or "download" in attr:
                self.skipped["restricted_link"] += 1
            else:
                self.current = {
                    "rank": self.total, "region": region, "href": attr["href"].strip(),
                    "caption": [], "alt": [], "aria": attr.get("aria-label", ""),
                    "title": attr.get("title", ""),
                }
        if hidden:
            return
        if tag == "base" and self.base is None and attr.get("href"):
            self.late_base = self.matches > 0
            self.base = _absolute(self.page, attr["href"].strip())
        if tag == "img" and self.current and attr.get("alt"):
            self.current["alt"].append(attr["alt"])

    def handle_data(self, data):
        if not self.hidden and self.current:
            self.current["caption"].append(data)

    def handle_endtag(self, tag):
        if tag == "a":
            self._finish()
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                _, self.hidden, self.region = self.stack[i]
                del self.stack[i:]
                break
        if tag in BLOCKS:
            self.handle_data(" ")

    def _finish(self):
        current, self.current = self.current, None
        if not current:
            return
        fields = [
            ("caption", "".join(current["caption"])), ("aria", current["aria"]),
            ("title", current["title"]), *(("alt", value) for value in current["alt"]),
        ]
        if not any(s.strip() for _, s in fields):
            self.skipped["unlabeled"] += 1
            return
        self.examined += 1
        match = _label(fields, self.patterns)
        if not match:
            return
        self.matches += 1
        base = self.page if self.base is None else self.base
        url, address = _address(current["href"], self.page, base)
        status = "navigation" if current["region"] != "body" else address
        self.status_counts[status] += 1
        row = {
            "rank": current["rank"], "region": current["region"],
            "url": url, "address": address, "status": status, **match,
        }
        # Preserve a position for each distinct candidate before any repeat or
        # marginal link. Ties keep the earlier label. This heap stays bounded.
        if status == "candidate":
            key = short_id(url, 16)
            priority = 2 if key in self.candidates else 3
            self.candidates.add(key)
        else:
            priority = 1 if status == "off_host" else 0
        entry = (priority, -row["rank"], row)
        if len(self.rows) < self.max_matches:
            heapq.heappush(self.rows, entry)
        elif entry > self.rows[0]:
            heapq.heapreplace(self.rows, entry)

    def result(self):
        self._finish()
        if self.restricted:
            raise FetchError("publisher_restriction")
        items = sorted((entry[-1] for entry in self.rows), key=lambda row: row["rank"])
        omitted = self.status_counts - Counter(row["status"] for row in items)
        return {
            "anchors": self.total, "examined": self.examined, "skipped": dict(self.skipped),
            "max_matches": self.max_matches, "omitted_matches": dict(omitted),
            "candidate_urls": len(self.candidates),
            "matches": self.matches, "remaining": self.matches - len(items), "items": items,
        }


def scan(text, page, patterns, *, max_matches=MAX_MATCHES):
    if type(max_matches) is not int or not 1 <= max_matches <= MAX_SAVED:
        raise ValueError(f"save between 1 and {MAX_SAVED} matched links")
    parser = HeadlineParser(page, patterns, max_matches)
    try:
        parser.feed(text)
        parser.close()
        # Resolve earlier links consistently if a malformed page sets its
        # document base after some of the links. No content is fetched.
        if parser.late_base:
            parser = HeadlineParser(page, patterns, max_matches, base=parser.base)
            parser.feed(text)
            parser.close()
        return parser.result()
    except (AssertionError, ValueError, RecursionError) as exc:
        raise FetchError("unreadable_html") from exc
