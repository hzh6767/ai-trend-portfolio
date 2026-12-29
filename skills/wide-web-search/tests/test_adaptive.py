"""Offline end-to-end checks for bounded, first-pass gap searches."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from tests.test_sources import CONFIG, EXAMPLES
from wide_web_search.adaptive import summarize
from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.combine import combine_documents
from wide_web_search.engine import search
from wide_web_search.exchange import load
from wide_web_search.model import utc
from wide_web_search.planner import preview
from wide_web_search.render import export
from wide_web_search.transport import FetchError


def report(run):
    doc = analyze(run)
    return summarize(doc.audit["jobs"], doc.hits)


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "run"
        intervals = patch.dict(SOURCES, {k: replace(v, interval=0) for k, v in SOURCES.items()})
        intervals.start()
        self.addCleanup(intervals.stop)
        self.cfg = settings("Aster", sources=["hn"], pages=1, retries=0, workers=1)
        self.calls = []

    def fetch(self, request, timeout):
        parts = urlsplit(request.url)
        self.assertEqual(parts.hostname, "hn.algolia.com")
        q = parse_qs(parts.query)["query"][0]
        self.calls.append(q)
        hits = [] if q == "Aster" else [
            {"title": "Aster AB-42", "url": "https://example.org/info"},
            {"title": "Aster", "url": "https://example.org/info?utm_campaign=duplicate"},
        ]
        return json.dumps({"hits": hits, "nbPages": 1}).encode()

    def test_empty_response_triggers_one_lookup_without_recursion_or_double_counting(self):
        run = search(self.cfg, fetcher=self.fetch)
        self.assertEqual(self.calls, ["Aster", "Aster overview"])
        self.assertEqual(run.attempts, 2)
        result = report(run)
        self.assertEqual((result["planned"], result["completed"], result["attempts"]), (1, 1, 1))
        self.assertEqual((result["urls"], result["new_urls"]), (1, 1))
        self.assertEqual(result["queries"][0]["trigger"], "empty_results")
        self.assertIn("AB-42", str(analyze(run).audit["leads"]))
        self.assertNotIn("AB-42", " ".join(self.calls))

    def test_opt_out_and_quick_never_issue_adaptive_requests(self):
        for cfg in (replace(self.cfg, mode="quick"), replace(self.cfg, expand=False)):
            self.calls.clear()
            self.assertEqual(preview(cfg)["adaptive_task_limit"], 0)
            self.assertIsNone(report(search(cfg, fetcher=self.fetch)))
            self.assertEqual(self.calls, ["Aster"])

    def test_primary_language_checks_content_instead_of_a_market_or_query_label(self):
        cfg = replace(self.cfg, languages=("zh", "en"))
        for title, expected in (("Aster in English", 2), ("Aster 使用指南", 1)):
            with self.subTest(title=title):
                payload = {"hits": [{"url": "https://example.org/info", "title": title}], "nbPages": 1}
                run = search(cfg, fetcher=lambda *_, data=payload: json.dumps(data).encode())
                self.assertEqual(run.rows[0]["status"], "ok")
                self.assertEqual(run.attempts, expected)
                if expected == 2:
                    result = report(run)
                    query = result["queries"][0]
                    self.assertEqual((query["trigger"], query["text"]), ("primary_language", "Aster 简介"))
                    self.assertEqual((result["urls"], result["new_urls"]), (1, 0))
                else:
                    self.assertIsNone(report(run))

    def test_task_cap_and_reroute_only_to_a_working_selected_free_service(self):
        cfg = settings("月面观测", sources=["duckduckgo", "bing-news", "wikipedia", "brave"],
                       pages=1, languages=["zh"], workers=1, retries=0)
        seen = []

        def fixture(request, timeout):
            parts = urlsplit(request.url)
            seen.append(parts.hostname)
            if parts.hostname in ("html.duckduckgo.com", "www.bing.com"):
                raise FetchError("rate_limited", stop=True, delay=300)
            if parts.hostname == "api.search.brave.com":
                return EXAMPLES["brave"]
            self.assertEqual(parts.hostname, "zh.wikipedia.org")
            return b'{"query":{"pages":[{"title":"unrelated","pageid":1}]}}'

        with patch.dict("os.environ", CONFIG):
            for mode, cap in (("deep", 2), ("exhaustive", 4)):
                seen.clear()
                run = search(replace(cfg, mode=mode), fetcher=fixture)
                result = report(run)
                self.assertEqual(result["planned"], cap)
                self.assertEqual(result["completed"], cap)
                self.assertEqual({r["source"] for r in result["queries"]}, {"wikipedia"})
                self.assertEqual(seen.count("html.duckduckgo.com"), 1)
                self.assertEqual(seen.count("www.bing.com"), 1)
                self.assertEqual(seen.count("zh.wikipedia.org"), 1 + cap)
                self.assertEqual(len(run.rows), len({r["key"] for r in run.rows}))
                self.assertTrue(all("月面观测" in r["text"] for r in result["queries"]))
                self.assertEqual(result["new_urls"], 0)
                if mode == "exhaustive":
                    self.assertEqual({r["trigger"] for r in result["queries"]}, {
                        "primary_language", "official_gap", "news_gap", "source_error",
                    })

    def test_no_probe_when_all_public_services_are_stopped_or_unavailable(self):
        cfg = replace(self.cfg, sources=("hn", "brave"))

        def fixture(request, timeout):
            if "algolia" in request.url:
                raise FetchError("challenge", stop=True)
            return EXAMPLES["brave"]

        with patch.dict("os.environ", CONFIG):
            self.assertIsNone(report(search(cfg, fetcher=fixture)))
        delayed = {"status": "empty", "items": [], "reason": "", "backoff": 1000, "fetched_at": utc()}
        with patch("wide_web_search.engine._attempt", return_value=delayed):
            run = search(self.cfg)
        self.assertEqual(run.attempts, 1)
        self.assertIsNone(report(run))

    def test_user_site_has_priority_and_only_subdomains_fill_a_site_gap(self):
        cfg = replace(self.cfg, sources=("google-news",), sites=("science.test",))
        for host, expected in (("news.science.test", False), ("notscience.test", True)):
            raw = (
                f"<rss><channel><item><title>Aster</title><link>https://{host}/article</link>"
                "</item></channel></rss>"
            ).encode()
            run = search(cfg, fetcher=lambda *_, data=raw: data)
            self.assertEqual(bool(report(run)), expected)
            if expected:
                query = report(run)["queries"][0]
                self.assertEqual(query["trigger"], "site_gap")
                self.assertEqual(query["text"], "Aster site:science.test")

    def test_no_replay_on_resume_and_merge_uses_scoped_provider_history(self):
        first = search(replace(self.cfg, budget=1), folder=self.path, fetcher=self.fetch)
        self.assertEqual(report(first)["queries"][0]["reason"], "budget")
        self.assertEqual(first.attempts, 1)
        second = search(self.cfg, folder=self.path, resume=True, fetcher=self.fetch)
        self.assertEqual((second.attempts, report(second)["new_urls"]), (1, 1))
        final = search(self.cfg, folder=self.path, resume=True, fetcher=self.fetch)
        self.assertEqual(self.calls, ["Aster", "Aster overview"])
        audit = report(final)
        self.assertEqual((final.attempts, audit["attempted"], audit["cached"]), (0, 0, 1))
        saved = self.path.parent / "saved"
        export(analyze(final), saved)
        doc = load(saved, require_manifest=True)
        self.assertEqual(doc.audit["adaptive_search"], audit)
        self.assertEqual(summarize(doc.audit["jobs"], doc.hits), audit)
        other = analyze(search(replace(self.cfg, topic="Other", mode="quick"), fetcher=self.fetch))
        both = combine_documents([(doc, None), (other, None)])
        combined = summarize(both.audit["jobs"], both.hits)
        self.assertEqual((combined["urls"], combined["new_urls"]), (1, 0))
        self.assertTrue(combined["queries"][0]["key"].startswith("R1/"))

    def test_early_priorities_are_not_displaced_by_gap_queries(self):
        cfg = replace(self.cfg, sources=("hn", "crossref"), aliases=("Alt",), budget=3,
                      details=("target",))
        seen = []

        def attempt(job, *_):
            seen.append((job.source, job.question.angle))
            return {"status": "empty", "items": [], "reason": "", "fetched_at": utc()}

        with patch("wide_web_search.engine._attempt", side_effect=attempt):
            run = search(cfg)
        self.assertEqual(run.attempts, 3)
        self.assertEqual(seen[:2], [("hn", "base"), ("crossref", "alias")])
        self.assertEqual(seen[2][1], "detail")
        self.assertEqual(report(run)["attempted"], 0)

    def test_a_probe_rate_limit_stays_visible_on_resume_without_replaying_requests(self):
        fetcher = Mock(side_effect=[
            b'{"hits":[],"nbPages":0}', FetchError("rate_limited", stop=True, delay=300),
        ])
        first = search(self.cfg, folder=self.path, fetcher=fetcher)
        again = search(self.cfg, folder=self.path, fetcher=fetcher, resume=True)
        self.assertEqual(fetcher.call_count, 2)
        self.assertEqual(again.attempts, 0)
        self.assertEqual([r["key"] for r in again.rows], [r["key"] for r in first.rows])
        query = report(again)["queries"][0]
        self.assertTrue(query["cached"])
        self.assertEqual((query["status"], query["reason"]), ("error", "rate_limited"))

    def test_late_recovery_keeps_the_previous_probe_and_rechecks_only_the_failed_source(self):
        cfg = replace(self.cfg, sources=("duckduckgo", "hn"), languages=("en",))
        restored = False

        def fixture(request, timeout):
            if "algolia" in request.url:
                return b'{"hits":[{"title":"Aster","url":"https://example.org/u"}],"nbPages":1}'
            if not restored:
                raise FetchError("timeout")
            return b'<a class="result__a" href="https://example.org/">Aster official website</a>'

        first = search(cfg, folder=self.path, fetcher=fixture)
        restored = True
        self.assertEqual(report(first)["completed"], 2)
        again = search(cfg, folder=self.path, fetcher=fixture, resume=True)
        original = {q["key"] for q in report(first)["queries"]}
        self.assertEqual({q["key"] for q in report(again)["queries"]}, original)
        self.assertEqual(report(again)["cached"], 2)
        self.assertTrue(all(row["source"] == "duckduckgo" for row in again.rows if row["attempts"]))

    def test_chinese_title_index_gets_an_exact_variant_before_generic_expansion(self):
        cfg = settings("轨道", sources=["wikipedia", "kocpc"], budget=3, workers=1, pages=1)
        page = {
            "title": "轨道", "varianttitles": {"zh-hans": "轨道", "zh-hant": "軌道"},
            "langlinks": [{"lang": "en", "title": "Orbit"}],
        }

        def fixture(request, timeout):
            parts = urlsplit(request.url)
            if parts.hostname == "zh.wikipedia.org":
                return json.dumps({"query": {"pages": [page]}}).encode()
            self.assertEqual(parts.hostname, "www.kocpc.com.tw")
            self.calls.append(parse_qs(parts.query)["search"][0])
            return b"[]"

        run = search(cfg, fetcher=fixture)
        self.assertEqual(self.calls, ["轨道", "軌道"])
        variants = [r for r in run.rows if r["source"] == "kocpc" and r["angle"] == "script_variant"]
        self.assertEqual(len(variants), 1)
        self.assertEqual(variants[0]["attempts"], 1)
        explicit = replace(cfg, mode="exhaustive", aliases=("Orbit",),
                           since="2024-01-01", until="2025-07-01")
        jobs = [r for r in preview(explicit)["tasks"] if r["source"] == "kocpc"]
        self.assertCountEqual([r["angle"] for r in jobs], ["base", "alias"])
