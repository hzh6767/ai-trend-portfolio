"""Title-bound bibliography lookups and reversible lead filtering."""
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from tests.test_focus_report import classified
from wide_web_search.analysis import _group, _rank
from wide_web_search.catalog import settings
from wide_web_search.endpoints import request_for
from wide_web_search.engine import service
from wide_web_search.model import Question, Task
from wide_web_search.parsers import parse
from wide_web_search.summary import page
from wide_web_search.transport import FetchError


def job(term="纸张"):
    return Task("wiki-citations", Question(term, "zh", "base"), 1, 2)


def records(text, **kw):
    v = {"revid": 75, "slots": {"main": {"content": text}}}
    row = {"title": "纸张", "ns": 0, "revisions": [v], **kw}
    return parse(job(), json.dumps({"query": {"pages": [row]}}).encode())


class Citations(unittest.TestCase):
    def test_limited_to_one_named_article_and_shared_pacing(self):
        self.assertNotIn("wiki-citations", settings("纸张", mode="quick").sources)
        self.assertIn("wiki-citations", settings("纸张").sources)
        self.assertEqual(service("wiki-citations"), service("wikipedia"))
        parts = urlsplit(request_for(job(), ("zh",)).url)
        self.assertEqual(parts.hostname, "zh.wikipedia.org")
        self.assertEqual(parse_qs(parts.query)["titles"], ["纸张"])
        with self.assertRaises(FetchError):
            request_for(job("纸张|苹果"), ("zh",))

    def test_templates_do_not_mix_or_transfer_unverified_metadata(self):
        rows = records("""
            {{Cite news |title=纸张的历史 |url=https://a.example/item?id=7&amp;lang=zh
             |publisher=文物馆 |archive-url=https://b.example/ |accessdate=2020-12-12}}
            {{cite web|url=https://a.example/item?id=7&amp;lang=zh|title=重复纸张}}
            {{Cite journal |title=书写材料 |url=http://c.example/ |quote=纸张的构造}}
            {{citation |url=https://d.example/ |title=无关报道}}
            {{cite book|url=https://e.example/}}{{cite web|title=纸张}}
        """)
        a, b = rows.items
        self.assertEqual(a.url, "https://a.example/item?id=7&lang=zh")
        self.assertEqual((a.title, a.publisher, a.published), ("纸张的历史", "文物馆", ""))
        self.assertTrue(a.via.endswith("?oldid=75"))
        self.assertEqual((b.title, b.snippet), ("书写材料", "纸张的构造"))

    def test_ignores_non_articles_unsafe_links_and_unusable_notes(self):
        example = "{{cite web|title=纸张|url=https://abc.example/}}"
        for kw in ({"ns": 1}, {"missing": True}, {"invalid": True}):
            self.assertFalse(records(example, **kw).items)
        self.assertFalse(records(
            "<!--" + example + "--><nowiki>" + example + "</nowiki>"
            + "{{cite web|title=纸张|url=http://localhost/}}"
            + "{{cite web|title=纸张|url=http://user:pass@foo.example/}}"
            + "{{cite web|title=纸张|url=https://abc.example/|url-status=dead}}"
            + "{{cite web|title=纸张|url=https://abc.example/|url=https://evil.example/}}"
        ).items)
        for bad in ({}, {"query": {"pages": None}}, {"query": {"pages": [None]}}):
            with self.assertRaises(FetchError):
                parse(job(), json.dumps(bad).encode())

    def test_natural_response_is_bounded(self):
        out = records("".join(
            "{{cite web|title=纸张|url=https://a.example/" + str(i) + "}}" for i in range(104)
        ))
        self.assertEqual((len(out.items), out.extra, out.omitted), (100, 98, 4))

    def test_leads_remain_available_under_all_and_explicit_filters(self):
        doc = classified()
        self.assertEqual(page(doc, focus="lead_only")["total"], 0)
        hit = next(v for v in doc.results if "hn" in v["sources"])
        hit["focus"].update(level="related", lead_only=True)
        self.assertEqual(page(doc, focus="lead_only")["results"][0]["id"], hit["id"])
        self.assertEqual(page(doc, focus="lead_only", sense="nature")["total"], 0)
        self.assertEqual(page(doc, focus="recommended")["total"], len(doc.results) - 2)
        self.assertEqual(page(doc)["total"], len(doc.results))

    def test_one_ranking_vote_for_two_views_of_the_same_page(self):
        cfg = settings("纸张")
        hits = [
            dict(source=name, title=title, url="https://a.example/", kind="outbound_link",
                 category="references", rank=rank, query="纸张", via="https://zh.wikipedia.org/wiki/P")
            for name, title, rank in [
                ("wiki-links", "a.example/", 1), ("wiki-citations", "纸张起源", 4)
            ]
        ]
        results, _, _ = _rank(cfg, ["纸张"], _group(cfg, hits, None), [], False, None)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["title"], "纸张起源")
        self.assertEqual(results[0]["hits"], [1, 2])
        self.assertEqual(results[0]["rrf"], round(1 / 61, 8))
