"""Checklist coverage, date ambiguity, alias choice and offline reanalysis."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tests.test_sources import task
from wide_web_search.analysis import analyze
from wide_web_search.calendar_dates import Day, calendar_day
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.details import phrase, targets
from wide_web_search.engine import search
from wide_web_search.exchange import load, merge
from wide_web_search.mcp import Session
from wide_web_search.model import Question, term_key
from wide_web_search.parsers import parse
from wide_web_search.planner import preview
from wide_web_search.reader import Article
from wide_web_search.render import export, markdown, web_report
from wide_web_search.storage import write_lines
from wide_web_search.summary import page


def feed(rows):
    return json.dumps({"hits": rows, "nbPages": 1}).encode()


class DetailMatching(unittest.TestCase):
    def test_multilingual_calendar_forms(self):
        expected = Day(2024, 6, 25)
        for text in (
            "2024-06-25",
            "2024/6/25",
            "2024年6月25日",
            "2024 年 6 月 25 日",
            "June 25th, 2024",
            "25 Jun 2024",
            "25 juin 2024",
            "25. Juni 2024",
            "25 de junio de 2024",
        ):
            with self.subTest(text=text):
                self.assertEqual(calendar_day(text), expected)
                self.assertTrue(phrase("2024-06-25").search("Date · " + text + "."))

    def test_no_year_inference_or_ambiguous_month_day_swap(self):
        exact = phrase("2024-06-25")
        for wrong in ("6月25日", "2016年6月25日", "May 25, 2024", "25/6/2024", "06/25"):
            self.assertFalse(exact.search(wrong))
        self.assertTrue(phrase("June 25").search("2024年6月25日"))
        self.assertFalse(calendar_day("2023-02-29"))
        self.assertTrue(calendar_day("2024-02-29"))
        self.assertFalse(calendar_day("June 2024"))

    def test_decimal_group_and_word_boundaries(self):
        for shown in ("1935.3", "1,935.3", "1 935.3", "１９３５．３"):
            self.assertTrue(phrase("1935.3").search(term_key(shown + "克")))
        for bad in ("11935.3", "1935.35", "19,1935.3", "x1935.3"):
            self.assertFalse(phrase("1935.3").search(bad))
        self.assertFalse(phrase("art").search("an article about a cart"))
        self.assertFalse(phrase("2024").search("12024"))
        self.assertTrue(phrase("art").search("the art works"))

    def test_quoted_text_and_dates_form_whole_targets(self):
        cfg = settings('Moon "Apollo 11" June 25, 2024 AB-123 1.5%')
        checklist, skipped = targets(cfg)
        self.assertEqual(
            [item.text for item in checklist], ["Apollo 11", "June 25, 2024", "AB-123", "1.5%"]
        )
        self.assertFalse(skipped)
        self.assertTrue(all(q.query.startswith("Moon ") for q in checklist))
        self.assertEqual(
            [t.text for t in targets(settings("月球「着陆」 2024年6月25日"))[0]],
            ["着陆", "2024年6月25日"],
        )

    def test_explicit_detail_language_and_stable_identity(self):
        cfg = settings("月球", aliases=["Moon"], details=["landing", "Landing", "轨道"])
        items = preview(cfg)["details"]
        self.assertEqual(
            [(i["query"], i["lang"]) for i in items], [("Moon landing", "en"), ("月球 轨道", "zh")]
        )
        self.assertEqual(cfg.details, ("landing", "轨道"))
        self.assertNotEqual(cfg.identity(), replace(cfg, details=()).identity())
        self.assertEqual(
            targets(replace(cfg, topic="月球 2024", expand=False))[0][0].text, "landing"
        )
        self.assertEqual(targets(settings("Moon 2024", expand=False)), ([], 0))
        for invalid in (None, "raw", [" "], ["x" * 121], ["X"] * 13):
            with self.assertRaises(ValueError):
                settings("Moon", details=invalid)

    def test_automatic_target_limit_is_reported(self):
        cfg = settings("Launch 1990 1991 1992 1993 1994 1995 1996 1997", sources=["hn"], budget=1)
        doc = analyze(search(cfg, fetcher=lambda *_: feed([])))
        self.assertEqual(len(doc.audit["details"]), 6)
        self.assertEqual(doc.audit["detail_overflow"], 2)
        self.assertIn("detail_limit", {x["code"] for x in doc.audit["gaps"]})

    def test_script_variants_require_an_exact_name(self):
        t = replace(task("wikipedia"), question=Question("天文台", "zh", "base"))
        pages = [
            {"title": "天文臺", "varianttitles": {"zh-hans": "天文台", "zh-hant": "天文臺"}},
            {
                "title": "天文台列表",
                "varianttitles": {"zh-hans": "天文台列表", "zh-hant": "天文臺列表"},
            },
        ]
        batch = parse(t, json.dumps({"query": {"pages": pages}}).encode())
        self.assertEqual(
            [(q.text, q.angle) for q in batch.suggestions], [("天文臺", "script_variant")]
        )
        self.assertTrue(batch.suggestions[0].origin.startswith("https://zh.wikipedia.org/wiki/"))

    def test_short_passages_cover_rare_terms_and_distinct_windows(self):
        paragraph = (
            "Moon landing was recorded in the archive. "
            + "ordinary details. " * 100
            + "Moon rover returned on 2024年6月25日 with 1,935.3 grams."
        )
        article = Article()
        article.feed("<main><p>" + paragraph + "</p></main>")
        entries = article.passages(["moon", "rover", "2024-06-25", "1935.3"])
        self.assertTrue(entries)
        self.assertIn("rover", entries[0][2])
        self.assertIn(entries[0][2], paragraph)
        self.assertLessEqual(len(entries[0][2]), 300)
        self.assertIn("characters", entries[0][3])

    def test_long_unicode_paragraph_does_not_lose_the_tail(self):
        text = "ß" * 34000 + " Observatory measurements for a moon landing were published."
        article = Article()
        article.feed("<p>" + text + "</p>")
        hit = article.passages(["moon"])[0]
        self.assertIn("moon", hit[2])
        self.assertIn(hit[2], text)
        self.assertLessEqual(len(hit[2]), 300)


class DetailResults(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(SOURCES, {"hn": replace(SOURCES["hn"], interval=0)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = settings(
            "Moon",
            mode="quick",
            sources=["hn"],
            details=["2024-06-25", "rover", "launch", "unseen"],
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    @staticmethod
    def fixture(spec, timeout):
        return feed(
            [
                {"url": "https://example.org/a", "title": "Moon mission · 25 June 2024"},
                {"url": "https://example.org/a?utm_campaign=b", "title": "June 25, 2024"},
                {"url": "https://example.org/b", "title": "Another rover; June 25"},
                {"url": "https://example.com/c", "title": "Moon mission 2016年6月25日"},
                {
                    "url": "https://example.org/unseen",
                    "title": "Launch on the Moon",
                    "author": "unseen",
                },
            ]
        )

    def test_deduplicate_and_separate_uncertain_dates(self):
        doc = analyze(search(self.cfg, fetcher=self.fixture))
        day, rover, launch, absent = doc.audit["details"]
        self.assertEqual((day["urls"], day["review_urls"], day["additional_urls"]), (1, 2, 2))
        self.assertEqual(day["dates"], {"2024-06-25": 1, "????-06-25": 1, "2016-06-25": 1})
        self.assertEqual((rover["urls"], rover["with_topic"]), (1, 0))
        self.assertEqual((launch["urls"], launch["with_topic"]), (1, 1))
        self.assertEqual(absent["urls"], 0)
        self.assertEqual(page(doc, match="unseen")["total"], 4)
        self.assertEqual(page(doc, detail="Unseen")["total"], 0)
        self.assertEqual(page(doc, detail="2024-06-25")["total"], 3)
        self.assertEqual(
            sum("date_review" in r for r in page(doc, detail="2024-06-25")["results"]), 2
        )
        self.assertIn("details_missing", {g["code"] for g in doc.audit["gaps"]})
        self.assertIn("details_dates", {g["code"] for g in doc.audit["gaps"]})
        self.assertIn("details_isolated", {g["code"] for g in doc.audit["gaps"]})
        self.assertIn("细节核对", markdown(doc))
        self.assertIn("checklist", web_report(doc))
        with self.assertRaises(ValueError):
            page(doc, detail="unknown")

    def test_unseen_terms_receive_priority_with_a_small_budget(self):
        calls = []

        def f(spec, t):
            calls.append(parse_qs(urlsplit(spec.url).query)["query"][0])
            return self.fixture(spec, t)

        run = search(replace(self.cfg, budget=2), fetcher=f)
        self.assertEqual(run.attempts, 2)
        self.assertEqual(calls, ["Moon", "Moon unseen"])

    def test_merged_excerpts_recompute_coverage(self):
        folder = self.root / "run"
        doc = analyze(search(self.cfg, folder=folder, fetcher=self.fixture))
        export(doc, folder)
        self.assertEqual(load(folder).audit["details"], doc.audit["details"])
        path = self.root / "other.jsonl"
        write_lines(
            path,
            [
                {
                    "title": "Observations",
                    "url": "https://example.org/source",
                    "quote": "An unseen rover on the Moon",
                    "locator": "Appendix",
                }
            ],
        )
        added = merge(folder, [path])
        detail = added.audit["details"][-1]
        self.assertEqual((detail["with_topic"], detail["quoted_urls"]), (1, 1))
        self.assertEqual(added.audit["counts"]["details_missing"], 0)
        self.assertEqual(page(added, detail="unseen")["total"], 1)

    def test_mcp_query_checklist_and_filtered_page(self):
        session = Session(runner=lambda cfg: search(cfg, fetcher=self.fixture))
        args = {"topic": "Moon", "details": ["launch", "unseen"], "sources": ["hn"]}
        plan = session.invoke("search_plan", args)
        self.assertEqual(len(plan["details"]), 2)
        result = session.invoke("web_search", args)
        rid = {"run_id": result["run_id"]}
        self.assertEqual(session.invoke("search_page", {**rid, "detail": "launch"})["total"], 1)
        self.assertEqual(session.invoke("search_audit", rid)["details"], result["details"])
