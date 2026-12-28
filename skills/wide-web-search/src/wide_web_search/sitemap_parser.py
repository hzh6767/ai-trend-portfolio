"""Stream a publisher's sitemap into bounded link labels without fetching any target."""

from __future__ import annotations

import gzip
import hashlib
import heapq
import io
import re
import zlib
from collections import Counter
from datetime import date, datetime
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from .details import CODE_DASHES, WESTERN
from .headline_parser import MAX_MATCHES, MAX_SAVED
from .link_labels import MatchBuffer, match_labels
from .transport import FetchError
from .urls import allowed_map, allowed_path, canonical, safe_url

MAX_BYTES = 12 * 1024 * 1024
MAX_ENTRIES = 50_000
MAX_CHILDREN = 2_000
MAX_DEPTH = 24
MAX_NODES = 500_000
XML_TYPES = (
    "text/xml", "application/xml", "application/gzip", "application/x-gzip",
    "text/plain", "application/octet-stream",
)
SITEMAP = {"", "http://www.sitemaps.org/schemas/sitemap/0.9"}
NEWS = "{http://www.google.com/schemas/sitemap-news/0.9}"
VIDEO = "{http://www.google.com/schemas/sitemap-video/1.1}"
IMAGE = "{http://www.google.com/schemas/sitemap-image/1.1}"
PATH_BREAK = re.compile(r"[-_/]+")
# Protect the internal dash in /history-sts-109-returns/ without minting
# identifiers from /sts/109, date prefixes or longer serial numbers.
PATH_CODE = re.compile(
    rf"(?<![{WESTERN}])([a-z]{{1,12}}[{CODE_DASHES}][0-9]{{1,12}}[a-z]?)"
    rf"(?![{WESTERN}]|[{CODE_DASHES}_.,][0-9])",
    re.IGNORECASE,
)
EXTRAS = (
    (NEWS + "news", NEWS + "title", "news_title"),
    (NEWS + "news", NEWS + "keywords", "news_keywords"),
    (VIDEO + "video", VIDEO + "title", "video_title"),
    (IMAGE + "image", IMAGE + "title", "image_title"),
    (IMAGE + "image", IMAGE + "caption", "image_caption"),
)


def _text(data):
    if len(data) > MAX_BYTES:
        raise FetchError("response_too_large")
    compressed = data.startswith(b"\x1f\x8b")
    if compressed:
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(MAX_BYTES + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise FetchError("invalid_gzip") from exc
        if len(data) > MAX_BYTES:
            raise FetchError("expanded_map_too_large")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FetchError("unsupported_encoding") from exc
    if "\x00" in text or re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        raise FetchError("unsupported_xml_declaration")
    return text, compressed


def _timestamp(raw):
    """Keep a publisher's timestamp spelling. Never substitute lastmod for publication."""
    value = (raw or "").strip()
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            date.fromisoformat(value)
        elif re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
            r"(?::[0-9]{2}(?:\.[0-9]{1,9})?)?(?:Z|[+-][0-9]{2}:[0-5][0-9])?", value,
        ):
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return ""
    except ValueError:
        return ""
    return value


def _labels(element, path, code_terms):
    if element is not None:
        for parent, tag, field in EXTRAS:
            for item in element.iterfind(parent + "/" + tag):
                if item.text:
                    yield field, item.text
    # Match the publisher's actual path separately from its human-readable
    # slug. A path is never article text, even when it contains a full title.
    decoded = unquote(path)
    yield "path", decoded
    words = PATH_BREAK.sub(" ", decoded).strip()
    if words and words != decoded:
        yield "slug", words
    if code_terms:
        fields = PATH_CODE.split(decoded)
        if len(fields) > 1:
            label = "".join(
                part if i % 2 else PATH_BREAK.sub(" ", part)
                for i, part in enumerate(fields)
            ).strip()
            if label and label not in (words, decoded):
                yield "slug_code", label


def _location(raw, page, child):
    link = safe_url(raw.strip())
    if not link:
        return "", "", "unusable"
    parts = urlsplit(link)
    host = urlsplit(page).hostname
    if parts.query or "?" in link:
        return "", parts.path, "query"
    if parts.hostname != host:
        return link, parts.path, "off_host"
    if parts.scheme != "https":
        return link, parts.path, "http"
    if child:
        target = allowed_map(link, {host})
        if target == page:
            return link, parts.path, "same_page"
        return (target or link), parts.path, "child" if target else "other_format"
    address = canonical(link)
    if address.partition("#")[0] == canonical(page):
        return "", parts.path, "same_page"
    return address, parts.path, "candidate" if allowed_path(address, {host}) else "other_format"


def _xml(text):
    """Yield top-level records only. Keep extension loc elements out of the URL stream."""
    root = None
    depth = 0
    nodes = 0
    try:
        for event, element in ET.iterparse(io.StringIO(text), events=("start", "end")):
            if event == "start":
                depth += 1
                nodes += 1
                if depth > MAX_DEPTH or nodes > MAX_NODES:
                    raise FetchError("map_structure_limit")
                if root is None:
                    root = element
                    namespace, _, name = root.tag.rpartition("}")
                    if namespace.lstrip("{") not in SITEMAP or name not in ("urlset", "sitemapindex"):
                        raise FetchError("unsupported_sitemap")
                    prefix = namespace + "}" if namespace else ""
                    tag = prefix + ("url" if name == "urlset" else "sitemap")
                    yield name, prefix, None
            else:
                if depth == 2:
                    yield ("entry" if element.tag == tag else "unknown"), prefix, element
                    root.remove(element)
                depth -= 1
    except (ET.ParseError, UnicodeError, ValueError) as exc:
        raise FetchError("invalid_xml") from exc


def _entries(text):
    first = text.lstrip()
    if not first:
        raise FetchError("empty_sitemap")
    if first.startswith("<"):
        yield from _xml(text)
    else:
        yield "text", "", None
        for line in io.StringIO(text, newline=None):
            if line.strip():
                yield "entry", "", line.strip()


def scan_map(data, page, patterns, *, max_matches=MAX_MATCHES):
    """Examine all entries or report a failure. Bound retained previews separately."""
    if type(max_matches) is not int or not 1 <= max_matches <= MAX_SAVED:
        raise ValueError(f"save between 1 and {MAX_SAVED} matched links")
    text, compressed = _text(data)
    rows = _entries(text)
    kind, _, _ = next(rows)
    is_index = kind == "sitemapindex"
    saved = MatchBuffer(max_matches)
    code_terms = any(PATH_CODE.search(term) for term in patterns)
    children = []
    child_counts = Counter()
    skipped = Counter()
    warnings = Counter()
    discovered = set()
    entries = examined = 0
    for shape, prefix, entry in rows:
        if shape == "unknown":
            warnings["unexpected_element"] += 1
            continue
        entries += 1
        if entries > MAX_ENTRIES:
            raise FetchError("map_entry_limit")
        if kind == "text":
            raw = entry
            element = None
        else:
            element = entry
            locations = element.findall(prefix + "loc")
            if len(locations) > 1:
                skipped["ambiguous_loc"] += 1
                continue
            if not locations or len(locations[0]) or not (locations[0].text or "").strip():
                skipped["missing_loc"] += 1
                continue
            raw = locations[0].text
        link, path, status = _location(raw, page, is_index)
        if status == "unusable":
            skipped["invalid_loc"] += 1
            continue
        examined += 1
        row = {"rank": entries, "url": link, "status": status}
        if element is not None:
            for label, tag in (
                ("lastmod", prefix + "lastmod"),
                ("news_published", NEWS + "news/" + NEWS + "publication_date"),
            ):
                raw_date = element.findtext(tag)
                if not raw_date:
                    continue
                stamp = _timestamp(raw_date)
                if stamp:
                    row[label] = stamp
                    if len(stamp) > 10 and not re.search(r"(Z|[+-]\d\d:\d\d)$", stamp):
                        row[label + "_local"] = True
                else:
                    warnings["invalid_" + label] += 1
        if is_index:
            # Preserve child positions and prioritize distinct eligible locations.
            child_counts[status] += 1
            priority = 0
            if status == "child":
                priority = 1 if link in discovered else 2
                discovered.add(link)
            record = (priority, -entries, row)
            if len(children) < MAX_CHILDREN:
                heapq.heappush(children, record)
            elif record > children[0]:
                heapq.heapreplace(children, record)
            continue
        match = match_labels(_labels(element, path, code_terms), patterns)
        if match:
            saved.add({**row, **match})
    if kind == "text" and not examined:
        raise FetchError("unsupported_sitemap")
    ordered = sorted((item[-1] for item in children), key=lambda child: child["rank"])
    lost = child_counts - Counter(r["status"] for r in ordered)
    return {
        "format": kind, "gzip": compressed, "sha256": hashlib.sha256(data).hexdigest(),
        "entries": entries, "examined": examined, "skipped": dict(skipped),
        "warnings": dict(warnings), "children": ordered, "omitted_children": dict(lost),
        "child_urls": len(discovered), **saved.result(),
    }
