"""No real providers are called by the suite."""

import json
import os
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from tests.test_sources import EXAMPLES
from wide_web_search.analysis import analyze, period
from wide_web_search.catalog import PUBLIC, SOURCES, settings
from wide_web_search.engine import search
from wide_web_search.model import Question, language
from wide_web_search.planner import angles, expansion, preview, seeds
from wide_web_search.storage import Checkpoints, read_json
from wide_web_search.transport import FetchError
from wide_web_search.urls import canonical, safe_url


def hn_page(spec, timeout):
    index = int(parse_qs(urlsplit(spec.url).query)["page"][0])
    return json.dumps(
        {
            "hits": [{"title": "Moon " + str(index), "url": "https://test.example/" + str(index)}],
            "nbPages": 3,
        }
    ).encode()


class SettingsTests(unittest.TestCase):
    def test_rejects_invalid_settings(self):
        for params in (
            {"sources": []},
            {"sources": ["other"]},
            {"page_size": 0},
            {"pages": 9},
            {"languages": ["xx"]},
            {"languages": []},
            {"sites": ["https://example.com"]},
            {"sites": ["user:pass@example.com"]},
            {"aliases": [" "]},
            {"budget": -1},
            {"workers": True},
            {"deadline": float("nan")},
            {"timeout": None},
            {"retries": 5},
            {"since": "2024-02-31"},
            {"until": "2024"},
            {"since": "2025-05-05", "until": "2025-01-01"},
        ):
            with self.subTest(params=params), self.assertRaises(ValueError):
                settings("Moon", **params)
        with self.assertRaises(ValueError):
            settings("  ")

    def test_normalization(self):
        s = settings(
            " Moon  ", aliases=["MOON", "月球", "月球"], sites=["NASA.gov"], sources=["hn", "hn"]
        )
        self.assertEqual(s.aliases, ("月球",))
        self.assertEqual(s.sites, ("nasa.gov",))
        self.assertEqual(s.sources, ("hn",))
        self.assertEqual(s.languages, ("en", "zh"))
        self.assertEqual(language("月の探査"), "ja")
        self.assertEqual(settings("月球").languages, ("zh", "en"))

    def test_opt_in_never_selected_by_default(self):
        with patch.dict(os.environ, {"BRAVE_SEARCH_API_KEY": "configured-for-test"}):
            for mode in ("quick", "deep", "exhaustive"):
                self.assertFalse(set(settings("Moon", mode=mode).sources) - set(PUBLIC))

    def test_planner_coverage(self):
        cfg = settings(
            "日食",
            aliases=["solar eclipse"],
            mode="exhaustive",
            sites=["nasa.gov"],
            since="2024-01-01",
            until="2025-12-31",
        )
        plan = preview(cfg)
        values = plan["web_queries"]
        self.assertIn("日食 争议 局限", values)
        self.assertIn("solar eclipse criticism limitations", values)
        self.assertIn("日食 2024", values)
        self.assertIn("日食 2025", values)
        self.assertIn("日食 site:nasa.gov", values)
        self.assertIn("日食 after:2023-12-31 before:2026-01-01", values)
        self.assertEqual(len(plan["tasks"]), len({x["key"] for x in plan["tasks"]}))
        self.assertTrue(
            all(x["page"] == 1 for x in plan["tasks"] if not SOURCES[x["source"]].pages)
        )

    def test_no_expand_keeps_explicit_terms(self):
        cfg = settings("Moon", expand=False, aliases=["月球"])
        self.assertEqual(preview(cfg)["web_queries"], ["Moon", "月球"])
        self.assertEqual(expansion(cfg, [])[0], seeds(cfg))

    def test_concentrated_host_adds_diversity_query(self):
        cfg = settings("Moon")
        data = [
            {"source": "wiby", "items": [{"url": "https://sample.org/" + str(i)} for i in range(4)]}
        ]
        terms, host = expansion(cfg, data)
        self.assertIn("Moon -site:sample.org", [x.text for x in angles(cfg, terms, host)])

    def test_date_precision(self):
        cfg = settings("Moon", since="2024-03-01", until="2024-12-31")
        self.assertEqual(period("2024", "published", cfg), "uncertain")
        self.assertEqual(period("2024-07", "published", cfg), "inside")
        self.assertEqual(period("2024-02-29", "published", cfg), "outside")
        self.assertEqual(period("2024-07-01", "indexed", cfg), "unknown")
        self.assertEqual(period("2024-07-01", "updated", cfg), "unknown")
        self.assertEqual(period("2024-99", "published", cfg), "unknown")
        self.assertEqual(period("", "published", cfg), "unknown")


class URLs(unittest.TestCase):
    def test_reject_unsafe_links(self):
        for url in (
            "javascript:alert(1)",
            "file:///etc/hosts",
            "data:text/html,x",
            "https://x.local/",
            "https://127.0.0.1/example",
            "https://[::1]",
            "http://169.254.169.254/",
            "https://a.b:99999/",
            "https://a.b/ a",
            "https://example.org\\@evil.org",
            "https://user:password@example.org",
            "https://[bad",
            "https://example.org/\ntext",
            "https://example.org/\u202eab",
            "https://example.org/<img>",
            "//example.org/",
        ):
            with self.subTest(url=url):
                self.assertFalse(safe_url(url))
                self.assertFalse(canonical(url))

    def test_tracking_only(self):
        self.assertEqual(
            canonical("HTTPS://Example.ORG:443/a?utm_source=x&x=1&gclid=2#part"),
            "https://example.org/a?x=1#part",
        )
        for link in (
            "https://example.org/a?v=1&v=2#part",
            "https://example.org/a?utm_campaign=c&sig=123",
            "https://example.org/#!/docs",
            "https://example.org/A?z=1&a=7",
        ):
            self.assertEqual(canonical(link), link)
        self.assertNotEqual(canonical("http://example.org"), canonical("https://example.org"))
        self.assertEqual(canonical("http://dx.doi.org/10.55/aBc"), "https://doi.org/10.55/abc")
        self.assertEqual(canonical("https://例子.中国"), "https://xn--fsqu00a.xn--fiqs8s/")

    def test_no_accidental_joins(self):
        variants = ["a", "A", "a/", "a?x=1", "a?x=2", "a#one", "a#two", "a?s=1&y=2", "a?y=2&s=1"]
        self.assertEqual(len({canonical("https://x.org/" + x) for x in variants}), len(variants))


class Engine(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "test"
        intervals = patch.dict(SOURCES, {k: replace(v, interval=0) for k, v in SOURCES.items()})
        intervals.start()
        self.addCleanup(intervals.stop)

    def test_parallel_services_and_hard_budget(self):
        gate = threading.Barrier(2, timeout=3)

        def worker(spec, timeout):
            gate.wait()
            return EXAMPLES["hn" if "algolia.com" in spec.url else "arxiv"]

        cfg = settings("Moon", sources=["hn", "arxiv", "github"], budget=2, workers=2, mode="quick")
        result = search(cfg, fetcher=worker)
        self.assertEqual(result.attempts, 2)
        self.assertEqual([r["status"] for r in result.rows], ["ok", "ok", "skipped"])
        self.assertEqual(result.rows[-1]["reason"], "budget")

    def test_no_next_page_after_exhaustion(self):
        cfg = settings("Moon", sources=["hn"], pages=5, page_size=1)
        result = search(cfg, fetcher=hn_page)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(result.rows[3]["reason"], "no_more")
        self.assertEqual(result.rows[4]["reason"], "no_more")
        doc = analyze(result)
        self.assertEqual(doc.audit["counts"]["unresolved"], 0)
        self.assertEqual(doc.audit["counts"]["capped"], 0)
        self.assertEqual([h["rank"] for h in doc.hits], [1, 2, 3])

    def test_large_datacite_response_retries_same_page_without_descriptions(self):
        cfg = settings(
            "Moon", sources=["datacite"], mode="quick", since="2023-01-01",
            until="2023-12-31", page_size=7, budget=3, retries=1,
        )
        seen = []

        def upstream(spec, timeout):
            params = parse_qs(urlsplit(spec.url).query)
            seen.append(params)
            if len(seen) == 2:
                raise FetchError("response_too_large")
            return EXAMPLES["datacite"]

        with patch.dict(SOURCES, {"datacite": replace(SOURCES["datacite"], interval=0)}):
            run = search(cfg, fetcher=upstream, folder=self.path)
            doc = analyze(run)
            cached = search(cfg, fetcher=upstream, folder=self.path, resume=True)
        self.assertEqual(run.attempts, 3)
        self.assertEqual(cached.attempts, 0)
        self.assertEqual(len(seen), 3)
        self.assertIn("descriptions", seen[1].pop("fields[dois]")[0])
        self.assertEqual(seen[2].pop("fields[dois]"), ["titles,publicationYear,publisher"])
        self.assertEqual(seen[1], seen[2])
        self.assertEqual(seen[1]["page[size]"], ["7"])
        self.assertEqual(seen[1]["query"], ["(Moon) AND publicationYear:[2023 TO 2023]"])
        self.assertNotIn("metadata_only", doc.hits[0])
        self.assertTrue(doc.hits[1]["metadata_only"])
        self.assertEqual(doc.audit["counts"]["metadata_only_hits"], 1)
        self.assertTrue(cached.rows[1]["metadata_only"])
        self.assertEqual(doc.audit["warnings"]["datacite_descriptions_omitted"], 1)
        self.assertIn("metadata_only", {g["code"] for g in doc.audit["gaps"]})
        self.assertEqual(doc.audit["date_search"]["windows"][0]["attempts"], 2)
        self.assertEqual(run.rows[1]["previous_failure"]["reason"], "response_too_large")

    def test_compact_retry_respects_the_budget_and_resume_uses_the_known_projection(self):
        cfg = settings("Moon", sources=["datacite"], mode="quick", budget=1, retries=1)
        worker = Mock(side_effect=[FetchError("response_too_large"), EXAMPLES["datacite"]])
        first = search(cfg, folder=self.path, fetcher=worker)
        self.assertEqual(first.attempts, 1)
        self.assertEqual(first.rows[0]["status"], "error")
        self.assertEqual(worker.call_count, 1)
        second = search(cfg, folder=self.path, fetcher=worker, resume=True)
        self.assertEqual(second.attempts, 1)
        self.assertEqual(second.rows[0]["status"], "ok")
        self.assertTrue(second.rows[0]["metadata_only"])
        self.assertNotIn("descriptions", worker.call_args.args[0].url)

    def test_size_fallback_cannot_loop_or_override_retry_settings(self):
        for source, retries, expected in (("datacite", 0, 1), ("datacite", 2, 2), ("hn", 2, 1)):
            cfg = settings("Moon", sources=[source], mode="quick", budget=3, retries=retries)
            worker = Mock(side_effect=FetchError("response_too_large"))
            run = search(cfg, fetcher=worker)
            self.assertEqual(run.attempts, expected)
            self.assertEqual(worker.call_count, expected)
            self.assertEqual(run.rows[0]["status"], "error")

    def test_retry_after_temporary_failure(self):
        f = Mock(side_effect=[FetchError("http_503", retryable=True), EXAMPLES["hn"]])
        cfg = settings("Moon", sources=["hn"], mode="quick", budget=2)
        result = search(cfg, fetcher=f)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.rows[0]["status"], "ok")
        self.assertEqual(result.rows[0]["previous_failure"]["reason"], "http_503")

    def test_retry_never_exceeds_budget_or_deadline(self):
        for cfg in (
            settings("Moon", sources=["hn"], budget=1),
            settings("Moon", sources=["hn"], deadline=2),
        ):
            result = search(
                cfg, fetcher=Mock(side_effect=FetchError("timeout", retryable=True, delay=35))
            )
            self.assertEqual(result.attempts, 1)
            self.assertEqual(result.rows[0]["status"], "error")

    def test_rate_limit_ends_lane_and_survives_resume(self):
        cfg = settings("Moon", sources=["hn"], aliases=["Satellite"], pages=3)
        f = Mock(side_effect=FetchError("rate_limited", stop=True, delay=15))
        first = search(cfg, fetcher=f, folder=self.path)
        self.assertEqual(first.attempts, 1)
        self.assertIn("source_stopped", first.rows[1]["reason"])
        again = search(cfg, fetcher=f, folder=self.path, resume=True)
        self.assertEqual(f.call_count, 1)
        self.assertEqual(again.attempts, 0)
        self.assertTrue(again.rows[0]["cached"])

    def test_followup_rate_limit_blocks_earlier_page_retries_on_resume(self):
        cfg = settings("Moon", sources=["hn"], aliases=["Satellite"], pages=2, retries=0)

        def upstream(spec, timeout):
            query = parse_qs(urlsplit(spec.url).query)
            if query["query"] == ["Moon"]:
                raise FetchError("temporary")
            if query["page"] == ["1"]:
                raise FetchError("rate_limited", stop=True, delay=90)
            return hn_page(spec, timeout)

        original = search(cfg, fetcher=upstream, folder=self.path)
        self.assertEqual(original.attempts, 3)
        should_not_run = Mock(side_effect=AssertionError("service must still be cooling down"))
        again = search(cfg, fetcher=should_not_run, folder=self.path, resume=True)
        self.assertEqual(again.attempts, 0)
        self.assertEqual(again.rows[0]["reason"], "source_stopped/rate_limited")

    def test_sequential_runs_respect_shared_service_backoff(self):
        clock = {}
        f = Mock(side_effect=FetchError("rate_limited", stop=True, delay=120))
        cfg = settings("Moon", mode="quick", sources=["hn"])
        search(cfg, pacing=clock, fetcher=f)
        again = search(replace(cfg, topic="Sun"), pacing=clock, fetcher=f)
        self.assertEqual(f.call_count, 1)
        self.assertEqual(again.rows[0]["reason"], "cooldown")

    def test_failure_isolation(self):
        def worker(spec, timeout):
            if "wikipedia" in spec.url:
                return b"<error>"
            return EXAMPLES["hn"]

        doc = analyze(
            search(settings("Moon", sources=["wikipedia", "hn"], mode="quick"), fetcher=worker)
        )
        self.assertEqual(doc.audit["counts"]["errors"], 1)
        self.assertEqual(len(doc.results), 1)
        self.assertTrue(doc.audit["unresolved_jobs"])

    def test_empty_provider_has_no_results_and_no_errors(self):
        cfg = settings("Moon", mode="quick", sources=["hn"])
        doc = analyze(search(cfg, fetcher=lambda *args: b'{"hits":[],"nbPages":0}'))
        self.assertEqual(doc.audit["counts"]["empty"], 1)
        self.assertIn("no_hits", [g["code"] for g in doc.audit["gaps"]])

    def test_source_restrictions_do_not_consume_budget(self):
        cfg = settings("月球", mode="quick", sources=["brave", "openlibrary", "hn"], budget=1)
        with patch.dict(os.environ, {}, clear=True):
            result = search(cfg, fetcher=hn_page)
        self.assertEqual(result.attempts, 1)
        self.assertEqual(
            [r["reason"] for r in result.rows], ["not_configured", "minimum_3_characters", ""]
        )

    def test_exact_translation_second_wave(self):
        cfg = settings("Moon", sources=["wikipedia"], pages=1)
        result = search(cfg, fetcher=lambda *args: EXAMPLES["wikipedia"])
        self.assertEqual(result.terms[1].text, "月球")
        self.assertTrue(result.terms[1].origin.startswith("https://en.wikipedia.org"))
        self.assertEqual([row["lang"] for row in result.rows], ["en", "zh"])
        self.assertEqual(result.attempts, 2)

    def test_resume_preserves_success_and_expands_pages(self):
        initial = settings("Moon", sources=["hn"], pages=2, page_size=1, budget=1)
        first = analyze(search(initial, folder=self.path, fetcher=hn_page))
        extended = replace(initial, budget=5, pages=3)
        second = analyze(search(extended, folder=self.path, fetcher=hn_page, resume=True))
        self.assertEqual(second.audit["attempts"], 2)
        self.assertEqual(second.audit["counts"]["cached"], 1)
        self.assertIn(first.results[0]["id"], [r["id"] for r in second.results])
        self.assertEqual(read_json(self.path / "run.json")["settings"]["pages"], 3)
        with self.assertRaisesRegex(ValueError, "cannot shrink"):
            search(initial, folder=self.path, fetcher=hn_page, resume=True)

    def test_resume_keeps_previous_adaptive_queries(self):
        cfg = settings("Moon")
        cache = Checkpoints(self.path, cfg, False)
        extra = [Question("Moon -site:example.org", "en", "diversify", "planner")]
        cache.retain(seeds(cfg), extra)
        cache = Checkpoints(self.path, cfg, True)
        next_extra = [Question("Moon -site:example.net", "en", "diversify", "planner")]
        cache.retain(seeds(cfg), next_extra)
        self.assertEqual(len(next_extra), 2)
        self.assertEqual(next_extra[0], extra[0])

    def test_resume_does_not_mix_topics_or_unrelated_files(self):
        cfg = settings("Moon", sources=["hn"], mode="quick")
        search(cfg, folder=self.path, fetcher=hn_page)
        with self.assertRaisesRegex(ValueError, "incompatible"):
            search(replace(cfg, topic="Sun"), folder=self.path, resume=True, fetcher=hn_page)
        with self.assertRaisesRegex(ValueError, "not empty"):
            search(cfg, folder=self.path, fetcher=hn_page)
        with self.assertRaisesRegex(ValueError, "requires"):
            search(cfg, resume=True, fetcher=hn_page)

    def test_invalid_checkpoint_is_reported(self):
        cfg = settings("Moon", sources=["hn"], mode="quick")
        first = search(cfg, folder=self.path, fetcher=hn_page)
        (self.path / ".checkpoint" / (first.rows[0]["key"] + ".json")).write_text(
            "{}", encoding="utf8"
        )
        with self.assertRaisesRegex(ValueError, "invalid checkpoint"):
            search(cfg, folder=self.path, resume=True, fetcher=hn_page)

    def test_saturation_counts_report_capped_task(self):
        cfg = settings("Moon", mode="quick", sources=["hn"])
        doc = analyze(search(cfg, fetcher=hn_page))
        self.assertEqual(doc.audit["counts"]["capped"], 1)
        self.assertIn("remaining_pages", [g["code"] for g in doc.audit["gaps"]])
