"""Named citations on one encyclopedia page. Never open a cited address."""

from __future__ import annotations

import re
from html import unescape
from urllib.parse import quote

from .model import Batch, Item, clean, term_key
from .transport import FetchError
from .urls import canonical, safe_url

# Intentionally support only simple, individually bounded templates. Never
# interpret transclusion, concatenate field fragments or fabricate a missing URL.
_TEMPLATE = re.compile(
    r"\{\{\s*(?:cit(?:e[ _]+(?:web|news|journal|book|report|magazine|conference|thesis)"
    r"|ation)|网页引用|網頁引用|新闻引用|新聞引用)\s*\|([^{}]{1,8192})\}\}", re.I
)
_SKIP = re.compile(r"<!--.*?(?:-->|\Z)|<(nowiki|pre|syntaxhighlight|code)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)
_WORD = re.compile(r"[a-zÀ-ž0-9]{3,}")
_HAN = re.compile(r"[\u3400-\u9fff]{2,}")


def _plain(value):
    value = re.sub(r"\[\[([^\[\]]{1,400})\]\]", r"\1", value)
    return clean(unescape(re.sub(r"<[^>]{0,256}>", " ", value).replace("''", "")), 600)


def _tokens(text):
    words = set(_WORD.findall(text)) - {"and", "the", "for", "from", "with", "www", "com"}
    for phrase in _HAN.findall(text):
        words.update(phrase[i:i + 2] for i in range(len(phrase) - 1))
    return words


def _fields(body):
    fields = {}
    for part in body.split("|"):
        key, sep, value = part.partition("=")
        key = key.strip().lower().replace("-", "").replace("_", "")
        if not sep or key in fields:
            return {}
        fields[key] = value.strip()
    return fields


def citations(task, obj):
    batch = Batch()
    pages = obj["query"]["pages"]
    if not isinstance(pages, list) or len(pages) != 1 or not isinstance(pages[0], dict):
        raise FetchError("invalid_response")
    page = pages[0]
    if "missing" in page or "invalid" in page or page.get("ns") != 0:
        return batch
    heading = page["title"]
    if not isinstance(heading, str) or not heading or not page.get("revisions"):
        raise FetchError("invalid_response")
    revision = page["revisions"][0]
    slot = revision["slots"]["main"]
    if slot.get("contentmodel", "wikitext") != "wikitext" or "texthidden" in slot:
        return batch
    text = slot["content"]
    if not isinstance(text, str):
        raise FetchError("invalid_response")
    via = f"https://{task.question.lang}.wikipedia.org/wiki/" + quote(heading.replace(" ", "_"), safe="()_-")
    if type(revision.get("revid")) is int and revision["revid"] > 0:
        via += "?oldid=" + str(revision["revid"])
    labels = {term_key(t) for t in (heading, task.question.text) if t.strip()}
    terms = set().union(*(_tokens(t) for t in labels))
    seen = set()
    strong, partial = [], []
    for match in _TEMPLATE.finditer(_SKIP.sub(" ", text)):
        fields = _fields(match[1])
        if fields.get("urlstatus", "").lower() in ("dead", "unfit", "usurped") or fields.get(
            "deadurl", ""
        ).lower() in ("yes", "true", "是"):
            continue
        title = _plain(fields.get("title", ""))
        if len(title) < 2 or re.match(r"(?i)https?://", title):
            continue
        excerpt = _plain(fields.get("quote", ""))
        candidate = term_key(title + " " + excerpt)
        exact = any(t in candidate for t in labels)
        if not exact and not terms.intersection(_tokens(candidate)):
            continue
        link = safe_url(unescape(fields.get("url", "")))
        if not link:
            continue
        key = canonical(link)
        if not key or key in seen:
            continue
        seen.add(key)
        # Access dates, archive dates and the revision time are not publication dates.
        item = Item(link, title, excerpt, publisher=_plain(fields.get("publisher", "")), via=via)
        (strong if exact else partial).append(item)
    batch.items = strong + partial
    return batch
