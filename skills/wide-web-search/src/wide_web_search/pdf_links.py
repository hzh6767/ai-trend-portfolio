"""Find static PDF links on an already inspected page, without another request."""

from __future__ import annotations

import heapq
from urllib.parse import urlsplit

from .headline_parser import HeadlineParser, _address
from .model import clean
from .pdf_index import label_terms
from .transport import FetchError
from .urls import allowed_pdf

MAX_LINKS = 128


class Attachments(HeadlineParser):
    """Reuse the HTML reader's visibility, navigation and nofollow decisions."""

    def __init__(self, page, patterns, generic, base=None):
        super().__init__(page, patterns, base=base)
        self.generic = generic
        self.heap = []
        self.links = {}
        self.omitted = 0

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            # "download" is an attachment hint. All other restrictions still apply.
            attrs = [(k, v) for k, v in attrs if k != "download"]
        late = tag == "base" and self.base is None and bool(self.links)
        super().handle_starttag(tag, attrs)
        if late:
            self.late_base = True

    def _finish(self):
        link, self.current = self.current, None
        if not link or link["region"] != "body" or ".pdf" not in link["href"].lower():
            return
        base = self.page if self.base is None else self.base
        url, status = _address(link["href"], self.page, base)
        if status != "other_format":
            return
        target = allowed_pdf(url, {urlsplit(self.page).hostname})
        if not target or target in self.links:
            return
        title = next((clean(v, 300) for v in (
            "".join(link["caption"]), link["aria"], link["title"], *link["alt"]
        ) if v.strip()), "")
        # A broad landing page needs a relevant name or path. On an article
        # with a text match, also retain generic labels like "Appendix".
        found = label_terms(target, [title], self.patterns)
        if not self.generic and not found:
            return
        rank = (len(found), -link["rank"], target)
        if len(self.links) >= MAX_LINKS:
            self.omitted += 1
            if rank <= self.heap[0]:
                return
            del self.links[heapq.heappop(self.heap)[2]]
        heapq.heappush(self.heap, rank)
        self.links[target] = {"rank": link["rank"], "url": target, "title": title or target}

    def result(self):
        self._finish()
        if self.restricted:
            return {}
        return {
            **({"pdf_links": sorted(self.links.values(), key=lambda r: r["rank"])} if self.links else {}),
            **({"pdf_links_omitted": self.omitted} if self.omitted else {}),
        }


def attachments(text, page, patterns=None, *, generic=False):
    if ".pdf" not in text.lower():
        return {}
    try:
        parser = Attachments(page, patterns or {}, generic or patterns is None)
        parser.feed(text)
        parser.close()
        if parser.late_base:
            parser = Attachments(page, patterns or {}, generic or patterns is None, base=parser.base)
            parser.feed(text)
            parser.close()
        return parser.result()
    except (AssertionError, ValueError, RecursionError, FetchError):
        # A malformed link cannot invalidate excerpts from a readable article.
        return {"pdf_link_error": True}
