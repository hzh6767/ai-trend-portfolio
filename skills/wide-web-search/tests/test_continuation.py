"""Keep provider records, even when result size or cursors differ from expectations."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tests.test_sources import RAW, URL, task
from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.endpoints import request_for
from wide_web_search.engine import search
from wide_web_search.parsers import parse
from wide_web_search.transport import FetchError


def outbound(orig, next_cursor=None):
    pages = [{"title": "Observatory", "extlinks": [{"url": URL + "/" + str(orig)}]}]
    response = {"query": {"pages": pages}}
    if next_cursor is not None:
        response["continue"] = {"elcontinue": next_cursor, "continue": "||"}
    return json.dumps(response).encode()


class Continuation(unittest.TestCase):
    def setUp(self):
        pace = patch.dict(
            SOURCES, {k: replace(SOURCES[k], interval=0) for k in ("wiki-links", "wikidata")}
        )
        pace.start()
        self.addCleanup(pace.stop)
        self.cfg = settings("Moon", mode="quick", sources=["wiki-links"], pages=4, page_size=1)

    def test_opaque_cursor_and_regenerated_checkpoint(self):
        asked = []

        def fetch(spec, timeout):
            query = parse_qs(urlsplit(spec.url).query)
            key = query.get("elcontinue", [None])[0]
            if key is not None:
                self.assertEqual(query["continue"], ["||"])
            asked.append(key)
            return outbound(
                len(asked), {None: "12345678", "12345678": "98765001", "98765001": None}[key]
            )

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            one = search(replace(self.cfg, pages=1), fetcher=fetch, folder=folder)
            self.assertEqual(analyze(one).audit["counts"]["capped"], 1)
            second = search(self.cfg, fetcher=fetch, folder=folder, resume=True)
            self.assertEqual(asked, [None, "12345678", "98765001"])
            self.assertEqual(second.attempts, 2)
            self.assertEqual(second.rows[3]["reason"], "no_more")
            doc = analyze(second)
            self.assertEqual(doc.audit["counts"]["capped"], 0)
            self.assertEqual([item["rank"] for item in doc.hits], [1, 2, 3])
            again = search(self.cfg, fetcher=fetch, folder=folder, resume=True)
            self.assertEqual(again.attempts, 0)
            self.assertEqual(analyze(again).hits, doc.hits)

    def test_cursor_cycle_is_a_gap(self):
        run = search(self.cfg, fetcher=lambda *_: outbound(1, "42"))
        self.assertEqual(run.attempts, 2)
        self.assertEqual(run.rows[2]["reason"], "repeated_cursor")
        self.assertGreater(analyze(run).audit["counts"]["unresolved"], 0)

    def test_invalid_cursor_never_turns_into_a_request(self):
        run = search(self.cfg, fetcher=lambda *_: outbound(1, "12&action=other"))
        self.assertEqual(run.attempts, 1)
        self.assertEqual(run.rows[1]["reason"], "missing_cursor")
        self.assertIn("invalid_continuation", run.rows[0]["warnings"])
        for value in ("", "2&url=x", "２", "9" * 21):
            with self.subTest(cursor=value), self.assertRaises(FetchError):
                request_for(replace(task("wiki-links", 2), cursor=value), ("en",))

    def test_wikidata_follows_supplied_offset(self):
        asked = []

        def fetch(spec, timeout):
            params = parse_qs(urlsplit(spec.url).query)
            asked.append(params.get("continue", [None])[0])
            response = {"search": [{"id": "Q" + str(len(asked)), "label": "Moon"}]}
            if len(asked) == 1:
                response["search-continue"] = 7
            return json.dumps(response).encode()

        run = search(replace(self.cfg, sources=("wikidata",), expand=False), fetcher=fetch)
        self.assertEqual(asked, [None, "7"])
        self.assertEqual(run.rows[2]["reason"], "no_more")
        self.assertEqual(len(analyze(run).results), 2)

    def test_wikipedia_extract_cursor_is_not_another_search_page(self):
        obj = {"query": {"pages": [{"title": "Moon"}]}, "continue": {"excontinue": 1}}
        self.assertFalse(parse(task("wikipedia"), json.dumps(obj).encode()).more)
        obj["continue"]["gsroffset"] = 10
        self.assertTrue(parse(task("wikipedia"), json.dumps(obj).encode()).more)

    def test_invalid_records_do_not_displace_good_ones(self):
        data = {
            "results": [{"url": "file:///missing", "title": "Bad"}, {"url": URL, "title": "Title"}]
        }
        batch = parse(replace(task("tavily"), size=1), json.dumps(data).encode())
        self.assertEqual([i.url for i in batch.items], [URL])
        self.assertEqual(batch.dropped, 1)
        self.assertEqual(batch.omitted, 0)

    def test_fixed_size_responses_keep_excess_and_state_limits(self):
        data = [None, {}] + [{"URL": f"{URL}/{n}"} for n in range(104)]
        cfg = replace(self.cfg, sources=("wiby",), pages=1, page_size=10)
        doc = analyze(search(cfg, fetcher=lambda *_: json.dumps(data).encode()))
        counts = doc.audit["counts"]
        self.assertEqual(counts["urls"], 100)
        self.assertEqual(counts["extra_retained"], 90)
        self.assertEqual(counts["omitted"], 4)
        self.assertEqual(counts["dropped"], 2)
        self.assertIn("source_warnings", {g["code"] for g in doc.audit["gaps"]})

    def test_bing_news_publisher_and_rejection_of_unusable_wrappers(self):
        data = RAW["bing-news"]
        record = parse(task("bing-news"), data).items[0]
        self.assertEqual(record.publisher, "Newsroom")
        self.assertEqual(record.url, URL)
        for invalid in (
            b"file%3A%2F%2F%2Fpath",
            b"https%3A%2F%2Fa.example&amp;url=https%3A%2F%2Fb.example",
        ):
            broken = data.replace(b"https%3A%2F%2Fexample.org%2Fresult", invalid)
            with self.assertRaisesRegex(FetchError, "no_usable"):
                parse(task("bing-news"), broken)
