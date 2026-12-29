"""Offline fixtures for provider-defined page lengths and partial MediaWiki replies."""

import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tests.test_sources import URL, task
from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.engine import search
from wide_web_search.parsers import parse
from wide_web_search.transport import FetchError


class SearxngPages(unittest.TestCase):
    def setUp(self):
        self.cfg = settings(
            "Moon", sources=["searxng"], mode="quick", expand=False, pages=4, page_size=10
        )
        self.asked = []

    def fetch(self, spec, timeout):
        params = parse_qs(urlsplit(spec.url).query)
        page = int(params["pageno"][0])
        self.asked.append(page)
        count = {1: 3, 2: 1, 3: 0}[page]
        return json.dumps(
            {
                "number_of_results": 0 if page == 2 else 21,
                "results": [{"url": f"{URL}/{page}/{i}", "title": "Moon"} for i in range(count)],
                "unresponsive_engines": [["example", "timeout"]] if page == 1 else [],
            }
        ).encode()

    def lookup(self, *, folder=None, resume=False, **options):
        with (
            patch.dict(os.environ, WWS_SEARXNG_URL="https://search.example.org"),
            patch.dict(SOURCES, searxng=replace(SOURCES["searxng"], interval=0)),
        ):
            return search(
                replace(self.cfg, **options), fetcher=self.fetch, folder=folder, resume=resume
            )

    def test_short_pages_continue_until_empty_even_if_total_is_zero(self):
        run = self.lookup()
        self.assertEqual(self.asked, [1, 2, 3])
        self.assertEqual(run.rows[0]["warnings"], ["unresponsive_engines"])
        self.assertEqual(run.rows[2]["status"], "empty")
        self.assertEqual(run.rows[3]["reason"], "no_more")
        doc = analyze(run)
        self.assertEqual(len(doc.results), 4)
        self.assertEqual([hit["rank"] for hit in doc.hits], [1, 2, 3, 4])
        self.assertEqual(doc.audit["counts"]["capped"], 0)

    def test_interleaved_queries_count_retained_hits_independently(self):
        # The first page is longer than the requested page size for both queries.
        doc = analyze(self.lookup(aliases=("Luna",), page_size=2, pages=2))
        self.assertEqual({h["query"] for h in doc.hits}, {"Moon", "Luna"})
        for query in ("Moon", "Luna"):
            self.assertEqual([h["rank"] for h in doc.hits if h["query"] == query], [1, 2, 3, 4])

    def test_legacy_short_page_resumes_without_refetching_or_rewriting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first = self.lookup(folder=folder, pages=1)
            path = folder / ".checkpoint" / (first.rows[0]["key"] + ".json")
            old = json.loads(path.read_text(encoding="utf-8"))
            old["more"] = False  # Written by 1.12.0 for a nonempty short page.
            path.write_text(json.dumps(old), encoding="utf-8")
            resumed = self.lookup(folder=folder, resume=True)
            self.assertEqual(self.asked, [1, 2, 3])
            self.assertEqual(resumed.attempts, 2)
            self.assertTrue(resumed.rows[0]["cached"])
            self.assertTrue(resumed.rows[0]["more"])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), old)
            again = self.lookup(folder=folder, resume=True)
            self.assertEqual(again.attempts, 0)
            self.assertEqual(analyze(again).hits, analyze(resumed).hits)
            self.assertEqual(again.rows[3]["reason"], "no_more")

    def test_short_pages_obey_request_and_page_limits(self):
        for options in ({"budget": 1}, {"pages": 1}):
            with self.subTest(options=options):
                self.asked.clear()
                run = self.lookup(**options)
                self.assertEqual(self.asked, [1])
                self.assertEqual(analyze(run).audit["counts"]["capped"], 1)
                if "budget" in options:
                    self.assertEqual(run.rows[1]["reason"], "budget")


class WikiPages(unittest.TestCase):
    def test_invalid_records_do_not_displace_later_hits(self):
        cases = {
            "wikidata": {"search": [{"id": "Q1"}, {}, {"id": "Q2"}], "search-continue": 7},
            "wikipedia": {
                "query": {
                    "pages": [
                        {"index": 2, "title": "Q2"},
                        None,
                        {"index": 1, "title": "Q1"},
                    ]
                },
                "continue": {"gsroffset": 3},
            },
            "wikinews": {
                "query": {"search": [{"title": "Q1"}, {"title": []}, {"title": "Q2"}]},
                "continue": {"sroffset": 3},
            },
        }
        for name, response in cases.items():
            with self.subTest(name=name):
                batch = parse(replace(task(name), size=2), json.dumps(response).encode())
                self.assertEqual([item.title for item in batch.items], ["Q1", "Q2"])
                self.assertEqual((batch.dropped, batch.omitted), (1, 0))
                self.assertTrue(batch.more)
                if name == "wikidata":
                    self.assertEqual(batch.cursor, "7")

    def test_outbound_pages_and_links_are_isolated_and_keep_provenance(self):
        response = {
            "query": {
                "pages": [
                    None,
                    {"title": "Broken", "extlinks": {}},
                    {
                        "title": "Moon",
                        "extlinks": [
                            {"url": URL},
                            {},
                            None,
                            {"url": "file:///bad"},
                            {"url": URL + "/2"},
                        ],
                    },
                ]
            },
            "continue": {"elcontinue": "701"},
        }
        batch = parse(task("wiki-links"), json.dumps(response).encode())
        self.assertEqual([item.url for item in batch.items], [URL, URL + "/2"])
        self.assertEqual({item.via for item in batch.items}, {"https://en.wikipedia.org/wiki/Moon"})
        self.assertEqual(batch.dropped, 5)
        self.assertEqual(batch.cursor, "701")
        self.assertTrue(batch.more)

    def test_invalid_optional_metadata_does_not_cost_a_valid_hit(self):
        pages = [
            {
                "index": None,
                "title": "Moon",
                "langlinks": [
                    {},
                    None,
                    {"lang": [], "title": "bad"},
                    {"lang": "zh", "title": "月球"},
                ],
            },
            {"index": 2, "title": "Satellite", "langlinks": None},
        ]
        batch = parse(task("wikipedia"), json.dumps({"query": {"pages": pages}}).encode())
        self.assertEqual(len(batch.items), 2)
        self.assertEqual([q.text for q in batch.suggestions], ["月球"])
        self.assertEqual(batch.dropped, 0)
        rows = [{"id": "Q1", "label": "Moon", "match": 1, "display": {"label": []}}]
        batch = parse(task("wikidata"), json.dumps({"search": rows}).encode())
        self.assertEqual(batch.items[0].title, "Moon")
        self.assertFalse(batch.suggestions)
        self.assertEqual(batch.dropped, 0)

    def test_unusable_pages_are_never_reported_as_empty(self):
        for name, field in (
            ("wikipedia", "pages"),
            ("wikinews", "search"),
            ("wiki-links", "pages"),
            ("wikidata", "search"),
        ):
            for invalid in ({}, [None, {}, {"title": " ", "id": " "}]):
                data = {field: invalid}
                if name != "wikidata":
                    data = {"query": data}
                with self.subTest(name=name, invalid=invalid), self.assertRaises(FetchError):
                    parse(task(name), json.dumps(data).encode())


class WikiOffsets(unittest.TestCase):
    def setUp(self):
        self.cfg = settings(
            "Moon", mode="quick", sources=["wikipedia", "wikinews"], pages=4, expand=False
        )
        self.asked = {}
        self.next = {0: 2, 2: 5}
        self.keys = {"wikipedia": "gsroffset", "wikinews": "sroffset"}
        paced = patch.dict(SOURCES, {k: replace(SOURCES[k], interval=0) for k in self.keys})
        paced.start()
        self.addCleanup(paced.stop)

    def fetch(self, spec, timeout):
        url = urlsplit(spec.url)
        name = url.hostname.split(".")[1]
        key = self.keys[name]
        offset = int(parse_qs(url.query)[key][0])
        self.asked.setdefault(name, []).append(offset)
        field = "pages" if name == "wikipedia" else "search"
        data = {"query": {field: [{"title": "Moon " + str(offset)}]}}
        if offset in self.next:
            data["continue"] = {key: self.next[offset], "continue": "-||"}
        return json.dumps(data).encode()

    def test_resume_uses_the_provider_offset_even_after_short_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            search(replace(self.cfg, pages=1), folder=folder, fetcher=self.fetch)
            resumed = search(self.cfg, folder=folder, resume=True, fetcher=self.fetch)
            self.assertEqual(self.asked, {name: [0, 2, 5] for name in self.keys})
            self.assertEqual(resumed.attempts, 4)
            self.assertEqual([h["rank"] for h in analyze(resumed).hits], [1, 1, 3, 3, 6, 6])
            self.assertEqual(
                [j.get("requested_cursor") for j in resumed.rows[2:6]], ["2", "2", "5", "5"]
            )
            self.assertEqual(analyze(resumed).audit["counts"]["capped"], 0)
            again = search(self.cfg, folder=folder, resume=True, fetcher=self.fetch)
            self.assertEqual(again.attempts, 0)
            self.assertEqual(analyze(resumed).hits, analyze(again).hits)

    def test_malformed_or_repeated_offsets_leave_a_visible_gap(self):
        for value in (None, "2&x=3", "３", False, 0, -1, "9" * 21, 2):
            with self.subTest(value=value):
                self.asked.clear()
                self.next = {0: 2, 2: value}
                result = search(self.cfg, fetcher=self.fetch)
                self.assertEqual(self.asked, {name: [0, 2] for name in self.keys})
                self.assertEqual(len(analyze(result).hits), 4)
                self.assertEqual(analyze(result).audit["counts"]["capped"], 2)
                for row in result.rows[4:6]:
                    self.assertIn(row["reason"], ("missing_cursor", "repeated_cursor"))

    def test_older_offsetless_checkpoints_keep_the_previous_estimate_and_report_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first = search(replace(self.cfg, pages=1), folder=folder, fetcher=self.fetch)
            for row in first.rows:
                path = folder / ".checkpoint" / (row["key"] + ".json")
                old = json.loads(path.read_text(encoding="utf-8"))
                old["cursor"] = ""
                path.write_text(json.dumps(old), encoding="utf-8")
            run = search(self.cfg, folder=folder, resume=True, fetcher=self.fetch)
            self.assertEqual(self.asked, {name: [0, 10] for name in self.keys})
            for row in run.rows[:2]:
                self.assertEqual(row["warnings"], ["estimated_offset"])
            self.assertIn("source_warnings", {gap["code"] for gap in analyze(run).audit["gaps"]})

    def test_bad_cursor_stays_blocked_across_resume(self):
        self.next = {0: "no"}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            search(replace(self.cfg, pages=1), folder=folder, fetcher=self.fetch)
            run = search(self.cfg, folder=folder, resume=True, fetcher=self.fetch)
            self.assertEqual(run.attempts, 0)
            self.assertEqual(self.asked, {name: [0] for name in self.keys})
            self.assertTrue(all(row["reason"] == "missing_cursor" for row in run.rows[2:4]))
            for row in run.rows[:2]:
                self.assertEqual(row["warnings"], ["invalid_continuation"])
