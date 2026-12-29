"""Language-specific defaults and pagination of public indexes. No live requests."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from tests.test_sources import JSON
from wide_web_search.analysis import analyze
from wide_web_search.catalog import DEEP, PUBLIC, QUICK, SOURCES, settings, source_list
from wide_web_search.cli import parser, search_settings
from wide_web_search.endpoints import request_for
from wide_web_search.engine import search
from wide_web_search.model import Question, Task
from wide_web_search.parsers import parse
from wide_web_search.storage import Checkpoints
from wide_web_search.transport import FetchError

WIKIS = ("wiktionary", "wikiquote", "wikibooks", "wikisource")
NEW = {*WIKIS, "kocpc"}
TERM = Question("苹果", "zh", "base")


class LanguageDefaults(unittest.TestCase):
    def test_only_first_language_enables_extra_defaults(self):
        self.assertEqual(settings("苹果", mode="quick").sources, QUICK)
        self.assertEqual(settings("苹果").sources, DEEP + ("wiktionary", "wikiquote", "kocpc"))
        self.assertEqual(settings("苹果", mode="exhaustive").sources, PUBLIC)
        for mode in ("deep", "exhaustive"):
            chinese = settings("Apple", mode=mode, languages=["zh", "en"])
            self.assertEqual(chinese.sources, settings("苹果", mode=mode).sources)
            english = settings("苹果", mode=mode, languages=["en", "zh"])
            self.assertEqual(english.sources, settings("Apple", mode=mode).sources)
            self.assertFalse(NEW.intersection(english.sources))
            self.assertEqual(tuple(s for s in chinese.sources if s not in NEW), english.sources)

    def test_explicit_sources_and_saved_chinese_search_are_stable(self):
        self.assertEqual(settings("苹果", sources=["hn"]).sources, ("hn",))
        self.assertEqual(settings("Apple", sources=["wikiquote"]).sources, ("wikiquote",))
        legacy = settings("苹果", sources=DEEP)
        with tempfile.TemporaryDirectory() as tmp:
            Checkpoints(Path(tmp), legacy, False)
            restored = search_settings(parser().parse_args(["search", "--resume", tmp]))
            self.assertEqual(restored, legacy)
            Checkpoints(Path(tmp), restored, True)

    def test_catalog_exposes_conditional_modes(self):
        entries = {row["id"]: row for row in source_list() if row.get("zh_first_modes")}
        self.assertEqual(set(entries), NEW)
        for name, row in entries.items():
            self.assertEqual(row["modes"], [])
            self.assertTrue(row["configured"])
            self.assertTrue(row["pagination"])
            modes = (
                ["exhaustive"] if name in ("wikibooks", "wikisource") else ["deep", "exhaustive"]
            )
            self.assertEqual(row["zh_first_modes"], modes)


class MediaWikiIndexes(unittest.TestCase):
    def test_real_project_hosts_and_search_snippets(self):
        for name in WIKIS:
            with self.subTest(source=name):
                job = Task(name, TERM, 1, 10)
                url = urlsplit(request_for(job, ("zh", "en")).url)
                self.assertEqual(url.netloc, "zh." + name + ".org")
                params = parse_qs(url.query)
                self.assertEqual(params["list"], ["search"])
                self.assertEqual(params["srsearch"], ["苹果"])
                payload = {
                    "query": {
                        "search": [
                            None,
                            {
                                "title": "食谱/苹果",
                                "snippet": "<span>苹果</span> &amp; 蘋果",
                                "timestamp": "2022-03-01T12:00:00Z",
                            },
                        ]
                    },
                    "continue": {"sroffset": 2},
                }
                batch = parse(job, json.dumps(payload).encode())
                self.assertEqual((batch.dropped, batch.cursor), (1, "2"))
                item = batch.items[0]
                self.assertEqual(urlsplit(item.url).netloc, url.netloc)
                self.assertEqual(unquote(urlsplit(item.url).path), "/wiki/食谱/苹果")
                self.assertEqual(item.snippet, "苹果 & 蘋果")
                self.assertEqual(item.published, "")  # Edit timestamps are not publication dates.
                second = replace(job, page=2, cursor=batch.cursor)
                followup = urlsplit(request_for(second, ("zh", "en")).url)
                self.assertEqual(parse_qs(followup.query)["sroffset"], ["2"])

    def test_offsets_reach_the_scheduler_and_rank_fusion(self):
        offsets = []

        def fetch(spec, timeout):
            offset = int(parse_qs(urlsplit(spec.url).query)["sroffset"][0])
            offsets.append(offset)
            rows = [{"title": "苹果" + str(offset)}]
            data = {"query": {"search": rows}}
            if offset == 0:
                data["continue"] = {"sroffset": 3}
            return json.dumps(data).encode()

        cfg = settings("苹果", sources=["wiktionary"], mode="quick", pages=3)
        with patch.dict(SOURCES, wiktionary=replace(SOURCES["wiktionary"], interval=0)):
            run = search(cfg, fetcher=fetch)
        self.assertEqual(offsets, [0, 3])
        self.assertEqual([h["rank"] for h in analyze(run).hits], [1, 4])
        self.assertEqual(run.rows[2]["reason"], "no_more")


class Kocpc(unittest.TestCase):
    def test_requested_fields_and_full_final_page(self):
        offsets = []
        rows = [
            dict(JSON["kocpc"][0], link=f"https://www.kocpc.com.tw/archives/{i}")
            for i in range(1, 5)
        ]

        def fetch(spec, timeout):
            parts = urlsplit(spec.url)
            self.assertEqual(parts.netloc, "www.kocpc.com.tw")
            self.assertEqual(parts.path, "/wp-json/wp/v2/posts")
            args = parse_qs(parts.query)
            self.assertEqual(args["_fields"], ["link,title,date"])
            self.assertEqual(args["orderby"], ["relevance"])
            self.assertEqual(args["search"], ["蘋果 & iPhone"])
            self.assertEqual(args["per_page"], ["3"])
            offset = int(args["offset"][0])
            offsets.append(offset)
            return json.dumps(rows[offset : offset + 3]).encode()

        cfg = settings("蘋果 & iPhone", sources=["kocpc"], mode="quick", pages=4, page_size=2)
        with patch.dict(SOURCES, kocpc=replace(SOURCES["kocpc"], interval=0)):
            run = search(cfg, fetcher=fetch)
        self.assertEqual(offsets, [0, 2])
        doc = analyze(run)
        self.assertEqual([h["url"] for h in doc.hits], [r["link"] for r in rows])
        self.assertEqual([h["rank"] for h in doc.hits], [1, 2, 3, 4])
        self.assertEqual(doc.audit["counts"]["omitted"], 0)
        self.assertEqual(doc.audit["counts"]["capped"], 0)

    def test_only_article_metadata_survives(self):
        job = Task("kocpc", TERM, 1, 10)
        valid = dict(JSON["kocpc"][0], title={"rendered": "蘋果 &amp; <i>iOS</i>"})
        valid["content"] = {"rendered": "must not be included"}
        rows = [None, dict(valid, link="https://example.org/archives/1"), valid]
        batch = parse(job, json.dumps(rows).encode())
        self.assertEqual(batch.dropped, 2)
        item = batch.items[0]
        self.assertEqual((item.title, item.snippet), ("蘋果 & iOS", ""))
        self.assertEqual((item.publisher, item.published), ("電腦王阿達", "2024-09-10"))
        self.assertFalse(parse(job, b"[]").more)
        for raw in (b'{"code":"failure"}', b'{"results":[]}', b"[{}]"):
            with self.assertRaises(FetchError):
                parse(job, raw)
