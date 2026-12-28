"""Parse a bounded publisher feed without fetching articles or embedded resources."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

from .model import clean
from .parsers import news_date
from .publisher_text import decode
from .urls import safe_url

MAX_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 2000
ATOM = "{http://www.w3.org/2005/Atom}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RSS = "{http://purl.org/rss/1.0/}"
DC = "{http://purl.org/dc/elements/1.1/}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
BASE = "{http://www.w3.org/XML/1998/namespace}base"
JSON_VERSIONS = ("https://jsonfeed.org/version/1", "https://jsonfeed.org/version/1.1")


@dataclass(frozen=True)
class Entry:
    title: str
    url: str
    fields: dict[str, str]
    published: str = ""
    date_kind: str = ""
    bad_date: bool = False
    related: tuple[tuple[str, str], ...] = ()
    withheld: tuple[str, ...] = ()
    unread_content: str = ""


@dataclass(frozen=True)
class Feed:
    format: str
    label: str
    entries: list[Entry]
    total: int
    more: bool = False
    encoding: str = "utf-8"
    namespace_spaces: int = 0


class FeedError(ValueError):
    """Only a stable reason code should be copied to the public audit."""


def text(value) -> str:
    return clean(value, MAX_BYTES) if isinstance(value, str) else ""


HIDDEN = {"script", "style", "noscript", "template", "iframe", "object", "svg", "canvas"}
BLOCK = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header",
    "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul",
}


# Some RSS descriptions contain an entire template including recommended
# articles. Keep those labels available for follow-up, outside the article text.
SECONDARY = re.compile(
    r"(?:^|[-_\s])(?:related|recommended|recommendations|read-more|more-news|"
    r"sidebar|see-also|also-read|post-navigation)(?:$|[-_\s])", re.I,
)
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"}
REDIRECT = re.compile(
    r"^(?:setTimeout\(\s*['\"]?redirect\b.{0,180}?)?(?:function redirect\(\)\s*\{\s*)?"
    r"(?:(?:window|document|self)\.)?location(?:\.href\s*=|\.(?:replace|assign)\(|\s*=)",
    re.I,
)


class _Markup(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.body = []
        self.other = []
        self.out = self.body
        self.stack = []

    def handle_data(self, data):
        if self.out is not None:
            self.out.append(data)

    def handle_starttag(self, tag, attrs):
        attr = {k: v or "" for k, v in attrs}
        if tag in BLOCK:
            self.handle_data(" ")
        if tag in VOID:
            return
        if len(self.stack) >= 128:
            raise FeedError("deep_markup")
        self.stack.append((tag, self.out))
        if self.out is None:
            return
        if (
            tag in HIDDEN or "hidden" in attr or attr.get("aria-hidden", "").lower() == "true"
            or re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                         attr.get("style", ""), re.I)
        ):
            self.out = None
            return
        secondary = tag in ("nav", "aside", "footer") or (
            attr.get("role", "").lower() in ("navigation", "complementary", "contentinfo")
            or SECONDARY.search(attr.get("class", "") + " " + attr.get("id", ""))
        )
        if (self.out is self.body and secondary) or (
            self.out is not self.body and tag == "a"
        ):
            self.out = []
            self.other.append((self.out, attr.get("href", "")))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.out = self.stack[i][1]
                del self.stack[i:]
                break
        if tag in BLOCK:
            self.handle_data(" ")

    def finish(self, related):
        if related is not None:
            for tokens, href in self.other:
                label = text("".join(tokens))
                if label:
                    related.append((label, href))
        return text("".join(self.body))


def html_text(value, related=None) -> str:
    if not isinstance(value, str):
        return ""
    parser = _Markup()
    try:
        parser.feed(value)
        parser.close()
    except FeedError:
        raise
    except (AssertionError, ValueError) as exc:
        raise FeedError("invalid_markup") from exc
    return parser.finish(related)


def xml_text(node, *, html=False, related=None) -> str:
    if node is None:
        return ""
    if len(node):
        parser = _Markup()

        def walk(el, depth):
            if depth > 64:
                raise FeedError("deep_markup")
            tag = el.tag.rsplit("}", 1)[-1].lower()
            parser.handle_starttag(tag, el.attrib.items())
            if el.text:
                parser.handle_data(el.text)
            for child in el:
                walk(child, depth + 1)
                if child.tail:
                    parser.handle_data(child.tail)
            parser.handle_endtag(tag)

        walk(node, 0)
        return parser.finish(related)
    if node.get("type", "").partition(";")[0].strip().lower() in ("html", "text/html") or html:
        return html_text(node.text, related)
    return text(node.text)


def link(value, base="") -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        raw = value.strip()
        return safe_url(urljoin(base, raw) if base else raw)
    except (UnicodeError, ValueError):
        return ""


def xml_base(node, base):
    return link(node.get(BASE), base) if BASE in node.attrib else base


def day(value) -> str:
    """Keep the calendar date *as stated*, with no conversion between zones."""
    value = text(value)
    if not value or len(value) > 128:
        return ""
    if re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[Tt ]|$)", value):
        try:
            return datetime.fromisoformat(value.removesuffix("Z")).date().isoformat()
        except ValueError:
            return ""
    return news_date(value)


def entry(title, url, fields, published="", updated="", *, related=(), unread="") -> Entry:
    date = day(published)
    kind = "published" if date else ""
    if not date and updated:
        date = day(updated)
        kind = "updated" if date else ""
    bad = (bool(published) and kind != "published") or (bool(updated) and not date)
    # Some feeds copy a redirect stub as plain text without the script tags.
    withheld = tuple(k for k, v in fields.items() if v and REDIRECT.match(v))
    body = {k: v for k, v in fields.items() if v and k not in withheld}
    references = tuple(dict.fromkeys((label, link(href, url)) for label, href in related))
    return Entry(title, url, body, date, kind, bad, references, withheld, unread)


def atom_entry(row, base):
    base = xml_base(row, base)
    urls = []
    for el in row.findall(ATOM + "link"):
        if el.get("rel", "alternate").lower() != "alternate":
            continue
        target = link(el.get("href"), xml_base(el, base))
        media = el.get("type", "").partition(";")[0].strip().lower()
        if target and media in ("", "text/html", "application/xhtml+xml"):
            urls.append(target)
    target = urls[0] if urls else link(row.findtext(ATOM + "id"))
    related = []
    fields = {"summary": xml_text(row.find(ATOM + "summary"), related=related)}
    content = row.find(ATOM + "content")
    unread = ""
    if content is not None:
        media = content.get("type", "text").partition(";")[0].strip().lower()
        if content.get("src"):
            unread = "external"
        elif media in ("text", "html", "xhtml", "text/html", "text/plain", "application/xhtml+xml"):
            fields["content"] = xml_text(content, related=related)
        else:
            unread = "unsupported"
    return entry(
        xml_text(row.find(ATOM + "title")), target, fields,
        row.findtext(ATOM + "published"), row.findtext(ATOM + "updated"), related=related, unread=unread,
    )


def rss_entry(row, base, ns):
    related = []
    base = xml_base(row, base)
    el = row.find(ns + "link")
    target = link(el.text, xml_base(el, base)) if el is not None else ""
    guid = row.find("guid")
    if not target and guid is not None and guid.get("isPermaLink", "true").lower() == "true":
        target = link(guid.text)
    if not target and ns == RSS:
        target = link(row.get(RDF + "about"), base)
    return entry(
        xml_text(row.find(ns + "title")), target,
        {
            "description": xml_text(row.find(ns + "description"), html=True, related=related),
            "content": xml_text(row.find(CONTENT), html=True, related=related),
        },
        row.findtext("pubDate") or row.findtext(DC + "date"), related=related,
    )


def json_entry(row):
    if not isinstance(row, dict):
        return Entry("", "", {})
    related = []
    target = link(row.get("url")) or link(row.get("external_url")) or link(row.get("id"))
    return entry(
        text(row.get("title")), target,
        {
            "summary": text(row.get("summary")),
            "text": text(row.get("content_text")),
            "html": html_text(row.get("content_html"), related),
        },
        row.get("date_published"), row.get("date_modified"), related=related,
    )


class _FeedTree(ET.TreeBuilder):
    # An HTML declaration inside a CDATA string is inert text. Reject actual
    # XML document types at the parser boundary, before their internal subset.
    def doctype(self, name, pubid, system):
        raise FeedError("unsupported_xml_declaration")


_ROOT = re.compile(r"(?:<\?xml\s[^?]*\?>\s*)?<(?:rss|feed|rdf:RDF)(?=\s)")
_ATTRIBUTE = re.compile(r"""(\s*)([A-Za-z_][\w.:-]*)\s*=\s*(?:"[^"<]*"|'[^'<]*')""")


def _separate_namespaces(value):
    """Handle adjacent xmlns attributes emitted by some RSS templates.

    Inspect only a bounded opening tag, respecting quoted attribute values.
    Never rewrite text, declarations, nested elements or general attributes.
    The entire result must still pass the original strict parser.
    """
    end = min(len(value), 16384)
    root = _ROOT.match(value, 0, end)
    if not root:
        return value, 0
    pos = root.end()
    previous_namespace = False
    gaps = []
    while pos < end:
        attr = _ATTRIBUTE.match(value, pos, end)
        if not attr:
            break
        namespace = attr[2] == "xmlns" or attr[2].startswith("xmlns:")
        if not attr[1]:
            if not (previous_namespace and namespace):
                return value, 0
            gaps.append(pos)
        pos = attr.end()
        previous_namespace = namespace
    if not gaps or not value[pos:end].lstrip().startswith((">", "/>")):
        return value, 0
    parts = [value[left:right] for left, right in zip([0, *gaps], [*gaps, len(value)], strict=True)]
    return " ".join(parts), len(gaps)


def _xml(value):
    try:
        return ET.fromstring(value, parser=ET.XMLParser(target=_FeedTree())), 0
    except ET.ParseError:
        repaired, spaces = _separate_namespaces(value)
        if not spaces:
            raise
        return ET.fromstring(repaired, parser=ET.XMLParser(target=_FeedTree())), spaces


def parse_feed(data: bytes, origin="") -> Feed:
    if len(data) > MAX_BYTES:
        raise FeedError("too_large")
    try:
        value, encoding = decode(data)
        value = value.strip()
    except UnicodeError as exc:
        raise FeedError("unsupported_encoding") from exc
    if value.startswith("{"):
        try:
            root = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise FeedError("invalid_json") from exc
        rows = root.get("items")
        if root.get("version") not in JSON_VERSIONS or not isinstance(rows, list):
            raise FeedError("unsupported_json_feed")
        return Feed(
            "json", text(root.get("title"))[:200], [json_entry(r) for r in rows[:MAX_ENTRIES]],
            len(rows), bool(root.get("next_url")),
        )
    if "\0" in value:
        raise FeedError("unsupported_xml_declaration")
    try:
        root, spaces = _xml(value)
    except FeedError:
        raise
    except (ET.ParseError, ValueError, RecursionError) as exc:
        raise FeedError("invalid_xml") from exc
    base = xml_base(root, safe_url(origin))
    if root.tag == ATOM + "feed":
        fmt, channel, ns = "atom", root, ATOM
        rows = root.findall(ATOM + "entry")
        items = [atom_entry(r, base) for r in rows[:MAX_ENTRIES]]
    elif root.tag in ("rss", RDF + "RDF"):
        fmt, ns = ("rdf", RSS) if root.tag == RDF + "RDF" else ("rss", "")
        channel = root.find(ns + "channel")
        if channel is None:
            raise FeedError("missing_channel")
        parent = root if ns else channel
        rows = parent.findall(ns + "item")
        if not ns:
            base = xml_base(channel, base)
        items = [rss_entry(r, base, ns) for r in rows[:MAX_ENTRIES]]
    else:
        raise FeedError("unsupported_xml_feed")
    more = any(
        el.get("rel", "").lower() in ("next", "prev-archive") and el.get("href")
        for el in channel.findall(ATOM + "link")
    )
    return Feed(fmt, xml_text(channel.find(ns + "title"))[:200], items, len(rows), more, encoding, spaces)
