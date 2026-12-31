"""Small response adapters. Unexpected markup is an error, never an empty success."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urlsplit
from xml.etree import ElementTree as ET

from .citations import citations
from .model import WIKI_OFFSETS, Batch, Item, Question, Task, clean, term_key
from .transport import FetchError
from .urls import hostname, safe_url


def plain(value) -> str:
    return clean(unescape(re.sub(r"<[^<>]{1,512}>", " ", str(value or "")[:6000])))


def names(value) -> str:
    if isinstance(value, list):
        return clean(", ".join(str(x) for x in value[:5]))
    return clean(value)


def date_parts(row: dict) -> str:
    elements = (row.get("published") or {}).get("date-parts", [[]])[0]
    if not elements or elements[0] is None:
        return ""
    return "-".join(str(int(x)).zfill(2) for x in elements[:3] if x)


def news_date(text) -> str:
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError, OverflowError, AttributeError):
        return ""


def normalized_term(value: str) -> str:
    return re.sub(r"[\s·・‐–-]+", "", term_key(value))


def propose(
    batch: Batch, task: Task, matched: str, label: str, lang: str, link: str, *, variant=False
):
    """Only expand an exact entity match. Overviews and ambiguous titles stay as leads."""
    if not isinstance(label, str) or not isinstance(matched, str):
        return
    term = clean(label, 120)
    if (
        normalized_term(matched) != normalized_term(task.question.text)
        or not term
        or (lang == task.question.lang and not variant)
        or term_key(term) == term_key(matched)
        or len(label) > 120
        or re.search(r'[:/\\<>{}\[\]"|=\n]', label)
        or not safe_url(link)
    ):
        return
    batch.suggestions.append(
        Question(term, lang, "script_variant" if variant else "translation", link)
    )


class WebParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[dict] = []
        self.field = ""
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        attr = dict(attrs)
        classes = (attr.get("class") or "").split()
        self.field = ""
        if "result__a" in classes:
            link = attr.get("href") or ""
            try:
                parts = urlsplit(link)
                if (
                    parts.hostname in ("duckduckgo.com", "html.duckduckgo.com")
                    and parts.path == "/l/"
                ):
                    link = (parse_qs(parts.query, max_num_fields=40).get("uddg") or [""])[0]
                elif link.startswith("//"):
                    link = "https:" + link
            except ValueError:
                link = ""
            self.rows.append({"url": link, "title": ""})
            self.field = "title"
        elif "result__snippet" in classes and self.rows:
            self.field = "snippet"
        self.parts = []

    def handle_data(self, data):
        if self.field:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.field:
            self.rows[-1][self.field] = clean("".join(self.parts))
            self.field = ""


def web(data: bytes) -> Batch:
    text = data.decode("utf-8", errors="replace")
    if re.search(
        r'id=["\'](?:anomaly|challenge)-form|class=["\']anomaly-modal|/anomaly\.js', text, re.I
    ):
        raise FetchError("challenge", stop=True)
    parser = WebParser()
    parser.feed(text)
    parser.close()
    if not parser.rows and not re.search(
        r"no-results__|class=[\"']no-results|<h1>\s*No results", text, re.I
    ):
        raise FetchError("unexpected_html", stop=True)
    return Batch([Item(**row) for row in parser.rows])


def news_link(value: str) -> str:
    """Resolve an explicit publisher URL in a Bing RSS record without a network request."""
    if not safe_url(value):
        return ""
    parts = urlsplit(value)
    if parts.hostname not in ("www.bing.com", "bing.com") or parts.path != "/news/apiclick.aspx":
        return value
    try:
        urls = parse_qs(parts.query, max_num_fields=40).get("url", [])
    except ValueError:
        return ""
    return urls[0] if len(urls) == 1 and safe_url(urls[0]) else ""


def xml_feed(task: Task, data: bytes) -> Batch:
    # Both feeds are UTF-8. Reject DTDs and entities before parsing.
    text = data.decode("utf-8-sig")
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper() or "\x00" in text:
        raise FetchError("invalid_xml")
    root = ET.fromstring(text)
    batch = Batch()
    if task.source == "arxiv":
        if root.tag != "{http://www.w3.org/2005/Atom}feed":
            raise FetchError("unexpected_xml")
        ns = "{http://www.w3.org/2005/Atom}"
        total = root.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults")
        batch.more = bool(total and int(total) > task.page * task.size)
        for row in root.findall(ns + "entry"):
            link = row.findtext(ns + "id", "")
            if "/api/errors" in link or row.findtext(ns + "title", "").strip() == "Error":
                raise FetchError("provider_error")
            link = link.replace("http://arxiv.org/", "https://arxiv.org/", 1)
            authors = [a.findtext(ns + "name", "") for a in row.findall(ns + "author")]
            batch.items.append(
                Item(
                    link,
                    row.findtext(ns + "title", ""),
                    row.findtext(ns + "summary", ""),
                    row.findtext(ns + "published", "")[:10],
                    names(authors),
                    "submitted",
                )
            )
    elif root.tag == "rss" and root.find("channel") is not None:
        for row in root.findall("channel/item"):
            url = row.findtext("link", "")
            publisher = row.findtext("source", "")
            if task.source == "bing-news":
                url = news_link(url)
                publisher = row.findtext("{*}Source", publisher)
            batch.items.append(
                Item(
                    url,
                    row.findtext("title", ""),
                    # News wrappers can have tag attributes much longer
                    # than the title. Never use a clipped URL as topic text.
                    plain(re.sub(r"<[^<>]{1,8192}>", " ", row.findtext("description", "")[:8192])),
                    news_date(row.findtext("pubDate")),
                    publisher,
                )
            )
    else:
        raise FetchError("unexpected_xml")
    return batch


def website_claims(task: Task, obj: dict) -> Batch:
    """Return Wikidata statements as directory leads. Never fetch their targets."""
    entity = task.entity
    if not entity:
        raise FetchError("missing_entity")
    claims = obj["claims"]
    # MediaWiki encodes an empty mapping as [] in some format versions.
    statements = [] if claims == [] else claims.get("P856", [])
    if not isinstance(statements, list):
        raise FetchError("invalid_response")
    batch = Batch()
    candidates = []
    for record in statements:
        if not isinstance(record, dict):
            batch.dropped += 1
            continue
        rank = record.get("rank")
        if rank == "deprecated":
            continue
        snak = record.get("mainsnak")
        if not isinstance(snak, dict) or snak.get("property") != "P856":
            batch.dropped += 1
            continue
        if snak.get("snaktype") in ("novalue", "somevalue"):
            continue
        value = snak.get("datavalue")
        url = value.get("value") if isinstance(value, dict) else None
        if (
            rank not in ("preferred", "normal")
            or snak.get("snaktype") != "value"
            or snak.get("datatype") != "url"
            or not safe_url(url)
        ):
            batch.dropped += 1
            continue
        candidates.append((rank, url))
    seen = set()
    for rank, url in sorted(candidates, key=lambda pair: pair[0] != "preferred"):
        if url in seen:
            continue
        seen.add(url)
        label = f"{entity.label} · {hostname(url)}"
        batch.items.append(
            Item(
                url, label, entity.description, publisher=f"Wikidata P856 ({rank})", via=entity.url
            )
        )
    return batch


def _wiki_text(row, *keys: str) -> str:
    """Optional labels and translations can be missing or malformed independently."""
    for key in keys:
        if not isinstance(row, dict):
            return ""
        row = row.get(key)
    return row if isinstance(row, str) and not re.search(r"[\ud800-\udfff]", row) else ""


def _wiki_rows(batch: Batch, rows, key="title"):
    """Require a result array but isolate bad records before sorting or quoting."""
    if not isinstance(rows, list):
        raise FetchError("invalid_response")
    for row in rows:
        if not _wiki_text(row, key).strip():
            batch.dropped += 1
            continue
        yield row


def _wiki_continuation(task: Task, obj: dict) -> Batch:
    """Follow only the search field, never a cursor for extracts or translations."""
    if task.source == "wikidata":
        data, key = obj, "search-continue"
    else:
        data = obj.get("continue", {})
        key = WIKI_OFFSETS.get(task.source, "elcontinue")
    if isinstance(data, dict) and key not in data:
        return Batch()
    value = data.get(key) if isinstance(data, dict) else None
    if isinstance(value, (str, int)) and re.fullmatch(r"[0-9]{1,20}", str(value)):
        if task.source not in WIKI_OFFSETS:
            return Batch(more=True, cursor=str(value))
        if int(value) > int(task.cursor or 0):
            return Batch(more=True, cursor=str(int(value)))
    return Batch(more=True, warnings=["invalid_continuation"])


def wiki(task: Task, obj: dict) -> Batch:
    name, lang = task.source, task.question.lang
    if name == "wikidata" and task.entity:
        return website_claims(task, obj)
    batch = _wiki_continuation(task, obj)
    if name == "wiki-links":
        if "query" not in obj and "batchcomplete" in obj:
            return batch
        for row in _wiki_rows(batch, obj["query"]["pages"]):
            ref = (
                "https://"
                + lang
                + ".wikipedia.org/wiki/"
                + quote(row["title"].replace(" ", "_"), safe="()_-")
            )
            links = row.get("extlinks", [])
            if not isinstance(links, list):
                batch.dropped += 1
                continue
            for entry in links:
                url = _wiki_text(entry, "url")
                if not safe_url(url):
                    batch.dropped += 1
                    continue
                title = hostname(url) + urlsplit(url).path
                batch.items.append(Item(url, title, via=ref))
        return batch
    if name == "wikidata":
        for row in _wiki_rows(batch, obj["search"], "id"):
            link = "https://www.wikidata.org/wiki/" + quote(row["id"], safe="")
            label = _wiki_text(row, "label") or row["id"]
            match = _wiki_text(row, "match", "text")
            actual_lang = _wiki_text(row, "display", "label", "language")
            if actual_lang:
                propose(batch, task, match, label, actual_lang, link)
            batch.items.append(Item(link, label, _wiki_text(row, "description")))
        if len({x.text for x in batch.suggestions}) > 1:
            batch.suggestions.clear()
            batch.warnings.append("ambiguous_labels")
        return batch
    if name == "wikipedia":
        if "query" not in obj and "batchcomplete" in obj:
            return batch
        rows = sorted(
            _wiki_rows(batch, obj["query"]["pages"]),
            key=lambda row: row["index"] if type(row.get("index")) is int else 0,
        )
    else:
        rows = _wiki_rows(batch, obj["query"]["search"])
    for row in rows:
        title = row["title"]
        path = quote(title.replace(" ", "_"), safe="()_-")
        link = f"https://{lang}.{name}.org/wiki/{path}"
        match = title
        variants = row.get("varianttitles")
        if lang == "zh" and isinstance(variants, dict):
            forms = [variants.get(key) for key in ("zh-hans", "zh-hant")]
            if any(
                isinstance(value, str)
                and normalized_term(value) == normalized_term(task.question.text)
                for value in forms
            ):
                match = task.question.text
                for value in forms:
                    propose(batch, task, match, value, lang, link, variant=True)
        labels = row.get("langlinks")
        if isinstance(labels, list):
            for label in labels:
                language = _wiki_text(label, "lang")
                if language:
                    propose(batch, task, match, _wiki_text(label, "title"), language, link)
        detail = _wiki_text(row, "extract") if name == "wikipedia" else plain(row.get("snippet"))
        batch.items.append(Item(link, title, detail))
    return batch


def kocpc(task: Task, rows: list) -> Batch:
    """Read public article metadata only. The lookahead belongs to the next page."""
    batch = Batch(more=len(rows) > task.size)
    for row in rows[: task.size]:
        link = safe_url(row.get("link")) if isinstance(row, dict) else ""
        if not re.fullmatch(r"https://www\.kocpc\.com\.tw/archives/[0-9]+/?", link):
            batch.dropped += 1
            continue
        title = row.get("title")
        text = title.get("rendered") if isinstance(title, dict) else ""
        try:
            day = datetime.fromisoformat(row.get("date", "")).date().isoformat()
        except (ValueError, TypeError):
            day = ""
        batch.items.append(
            Item(
                link,
                plain(text) if isinstance(text, str) else "",
                published=day,
                publisher="電腦王阿達",
            )
        )
    return batch


def _mwmbl(obj) -> Batch:
    """Preserve adjacent highlight spans, including CJK and embedded spaces."""
    if not isinstance(obj, list):
        raise FetchError("unexpected_json")

    def spans(parts):
        if not isinstance(parts, list):
            raise ValueError("invalid text spans")
        return "".join(part["value"] for part in parts)

    batch = Batch()
    for row in obj:
        try:
            batch.items.append(Item(row["url"], spans(row["title"]), spans(row.get("extract", []))))
        except (KeyError, TypeError, AttributeError, ValueError):
            batch.dropped += 1
    return batch


def _catalog_excerpt(row):
    # Subjects are high-signal metadata for otherwise opaque catalog headings.
    # Keep room for an actual description and never use the query as a snippet.
    def text(value, limit):
        if isinstance(value, list):
            parts = (plain(t[:limit * 4]) for t in value[:8] if isinstance(t, str))
            return ", ".join(t for t in parts if t)[:limit]
        return plain(value)[:limit] if isinstance(value, str) else ""

    subjects = text(row.get("subject"), 180)
    description = text(row.get("description"), 560)
    return " · ".join(dict.fromkeys(x for x in [subjects, description] if x))


def parse_item(name: str, row: dict) -> Item:
    if name == "europepmc":
        source, record = row["source"], row["id"]
        if not re.fullmatch(r"[A-Z0-9]{1,12}", source) or not re.fullmatch(r"[\w.-]{1,100}", record):
            raise ValueError("invalid article identifier")
        if record in (".", ".."):
            raise ValueError("invalid article identifier")
        return Item(
            f"https://europepmc.org/article/{source}/{record}",
            plain(row["title"]), names(row.get("authorString")),
            clean(row.get("firstPublicationDate") or row.get("pubYear")),
            clean(row.get("journalTitle")), "first_published",
        )
    if name == "crossref":
        return Item(
            row.get("URL") or "https://doi.org/" + quote(row["DOI"], safe="/:._-"),
            plain((row.get("title") or [""])[0]),
            plain(row.get("abstract")) if isinstance(row.get("abstract"), str) else "",
            date_parts(row),
            row.get("publisher", ""),
        )
    if name == "openalex":
        source = (row.get("primary_location") or {}).get("source") or {}
        return Item(
            row.get("doi") or row["id"],
            row["title"],
            "",
            row.get("publication_date", ""),
            source.get("display_name", ""),
        )
    if name == "datacite":
        meta = row["attributes"]
        return Item(
            "https://doi.org/" + quote(row["id"], safe="/:._-"),
            (meta.get("titles") or [{}])[0].get("title", ""),
            plain((meta.get("descriptions") or [{}])[0].get("description", "")),
            clean(meta.get("publicationYear")),
            meta.get("publisher", ""),
        )
    if name == "archive":
        return Item(
            "https://archive.org/details/" + quote(row["identifier"], safe=""),
            names(row["title"]),
            _catalog_excerpt(row),
            clean(row.get("date"))[:10],
            names(row.get("creator")),
            "catalog_date",
        )
    if name == "openlibrary":
        if not row["key"].startswith("/works/"):
            raise ValueError("invalid library record")
        return Item(
            "https://openlibrary.org" + row["key"],
            row["title"],
            "",
            clean(row.get("first_publish_year")),
            names(row.get("author_name")),
            "first_published",
        )
    if name == "github":
        if row.get("private") is not False:
            raise ValueError("not public")
        return Item(
            row["html_url"],
            row["full_name"],
            row.get("description") or "",
            clean(row.get("updated_at"))[:10],
            (row.get("owner") or {}).get("login", ""),
            "updated",
        )
    if name == "hn":
        return Item(
            row.get("url")
            or "https://news.ycombinator.com/item?id=" + quote(row["objectID"], safe=""),
            row["title"],
            plain(row.get("story_text", "")),
            clean(row.get("created_at"))[:10],
            row.get("author", ""),
            "submitted",
        )
    if name == "stackoverflow":
        stamp = row.get("creation_date")
        created = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat() if stamp else ""
        return Item(
            row["link"],
            unescape(row["title"]),
            names(row.get("tags")),
            created,
            "Stack Overflow",
            "asked",
        )
    if name == "gdelt":
        seen = clean(row.get("seendate"))
        day = f"{seen[:4]}-{seen[4:6]}-{seen[6:8]}" if seen else ""
        return Item(row["url"], row["title"], "", day, row.get("domain", ""), "indexed")
    if name == "bocha":
        return Item(
            row["url"],
            plain(row["name"]),
            plain(row.get("summary") or row.get("snippet", "")),
            clean(row.get("datePublished"))[:10],
            row.get("siteName", ""),
        )
    if name in ("brave", "brave-news", "tavily", "searxng"):
        return Item(
            row["url"],
            plain(row["title"]),
            plain(row.get("description", row.get("content", ""))),
            clean(row.get("published_date", row.get("publishedDate", "")))[:10],
        )
    raise ValueError("unknown source")


def other_json(task: Task, obj: dict) -> Batch:
    name, cut = task.source, task.page * task.size
    batch = Batch()
    if name == "europepmc":
        rows = obj["resultList"]["result"]
        batch.more = int(obj["hitCount"]) > cut
    elif name == "crossref":
        result = obj["message"]
        rows = result["items"]
        batch.more = int(result["total-results"]) > cut
    elif name == "openalex":
        rows = obj["results"]
        batch.more = int(obj["meta"]["count"]) > cut
    elif name == "datacite":
        rows = obj["data"]
        batch.more = int(obj["meta"]["total"]) > cut
    elif name == "archive":
        result = obj["response"]
        rows = result["docs"]
        batch.more = int(result["numFound"]) > cut
    elif name == "openlibrary":
        rows = obj["docs"]
        batch.more = int(obj["numFound"]) > cut
    elif name == "github":
        rows = obj["items"]
        batch.more = int(obj["total_count"]) > cut
        if obj.get("incomplete_results"):
            batch.warnings.append("provider_incomplete")
    elif name == "hn":
        rows = obj["hits"]
        batch.more = int(obj["nbPages"]) > task.page
    elif name == "stackoverflow":
        rows = obj["items"]
        batch.more = bool(obj["has_more"])
        batch.backoff = float(obj.get("backoff", 0))
        if not 0 <= batch.backoff <= 86400:
            raise FetchError("invalid_backoff", stop=True)
        if obj.get("quota_remaining") == 0:
            batch.warnings.append("quota_exhausted")
            batch.backoff = 86400
    elif name == "gdelt":
        rows = obj["articles"]
        batch.more = len(rows) >= task.size
    elif name == "bocha":
        if obj.get("code") not in (200, "200"):
            raise FetchError("provider_error", stop=True)
        result = obj["data"]["webPages"]
        rows = result["value"]
        batch.more = int(result.get("totalEstimatedMatches", cut + 1)) > cut and bool(rows)
    elif name == "brave":
        if "web" not in obj and "query" not in obj:
            raise FetchError("unexpected_json")
        rows = obj.get("web", {}).get("results", [])
        batch.more = bool(
            obj.get("query", {}).get("more_results_available", len(rows) >= task.size)
        )
    elif name == "searxng":
        rows = obj["results"]
        # SearXNG accepts pageno, not our page size. Its estimated total can
        # even be zero on a nonempty page. Probe only within the existing plan.
        batch.more = bool(rows)
        if obj.get("unresponsive_engines"):
            batch.warnings.append("unresponsive_engines")
    else:
        rows = obj["results"]
        batch.more = len(rows) >= task.size
    if not isinstance(rows, list):
        raise FetchError("unexpected_json")
    for row in rows:
        try:
            batch.items.append(parse_item(name, row))
        except (
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            ValueError,
            OverflowError,
            OSError,
        ):
            batch.dropped += 1
    return batch


def parse(task: Task, data: bytes) -> Batch:
    try:
        if task.source == "duckduckgo":
            batch = web(data)
        elif task.source in ("bing-news", "google-news", "arxiv"):
            batch = xml_feed(task, data)
        else:
            obj = json.loads(data)
            if task.source == "mwmbl":
                batch = _mwmbl(obj)
            elif task.source == "kocpc":
                if not isinstance(obj, list):
                    raise FetchError("unexpected_json")
                batch = kocpc(task, obj)
            elif task.source == "wiby" and isinstance(obj, list):
                batch = Batch()
                for row in obj:
                    if not isinstance(row, dict) or not row.get("URL"):
                        batch.dropped += 1
                        continue
                    batch.items.append(
                        Item(
                            row["URL"],
                            plain(row.get("Title") or row["URL"]),
                            plain(row.get("Snippet") or row.get("Description")),
                        )
                    )
            elif not isinstance(obj, dict):
                raise FetchError("unexpected_json")
            elif "error" in obj or "error_id" in obj:
                raise FetchError("provider_error")
            elif task.source == "wiki-citations":
                batch = citations(task, obj)
            else:
                batch = (
                    wiki(task, obj)
                    if task.source in WIKI_OFFSETS or task.source in ("wikidata", "wiki-links")
                    else other_json(task, obj)
                )
        # Some feeds and indexes ignore page sizes. Preserve the whole natural
        # response up to a bounded limit, without extra requests. Invalid records
        # must not displace usable results later in the same response.
        fixed = {"bing-news", "google-news", "duckduckgo", "wiby", "mwmbl", "searxng"}
        cap = 100 if task.source in fixed or task.source == "wiki-citations" else task.size
        valid = []
        for item in batch.items:
            if not safe_url(item.url):
                batch.dropped += 1
                continue
            if len(valid) >= cap:
                batch.omitted += 1
                continue
            title = clean(item.title, 500) if isinstance(item.title, str) else ""
            if not title:
                batch.warnings.append("missing_title")
                title = clean(item.url, 500)
            valid.append(
                Item(
                    item.url,
                    title,
                    clean(item.snippet, 1200),
                    clean(item.published, 32),
                    clean(item.publisher, 200),
                    item.date_kind,
                    item.via,
                )
            )
        if not valid and batch.dropped:
            raise FetchError("no_usable_records")
        if batch.omitted:
            batch.more = True
            batch.warnings.append("page_clipped")
        batch.extra = max(0, len(valid) - task.size)
        batch.items = valid
        return batch
    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        OverflowError,
        ET.ParseError,
        RecursionError,
        AssertionError,
    ) as exc:
        raise FetchError("invalid_response") from exc
