"""Offline public-index allocation, evidence, failover and replay."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tests.test_sources import CONFIG
from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.combine import combine_documents
from wide_web_search.engine import search
from wide_web_search.exchange import load
from wide_web_search.model import Question, Task, utc
from wide_web_search.planner import preview
from wide_web_search.render import export
from wide_web_search.routing import allocate, summarize


def item(title, host="sample.test", path="one"):
    return {"title": title, "url": f"https://{host}/{path}"}


def ok(*items, more=False):
    return {"status": "ok" if items else "empty", "items": list(items),
            "fetched_at": utc(), "reason": "", "more": more}


def summary(run):
    doc = analyze(run)
    return summarize(doc.audit["jobs"], doc.hits)


class RoutingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "test"
        stub = patch.dict(SOURCES, {k: replace(v, interval=0) for k, v in SOURCES.items()})
        stub.start()
        self.addCleanup(stub.stop)
        self.cfg = settings("Aster", sources=["wikipedia", "hn"], languages=["en"],
                            workers=1, pages=1, retries=0)
        self.calls = []

    def fetch(self, request, timeout):
        parts = urlsplit(request.url)
        params = parse_qs(parts.query)
        self.calls.append(parts.hostname)
        if parts.hostname == "en.wikipedia.org":
            return b'{"query":{"pages":[{"title":"Aster Observatory"}]}}'
        self.assertEqual(parts.hostname, "hn.algolia.com")
        query = params["query"][0]
        if query == "Aster":
            return b'{"hits":[],"nbPages":0}'
        self.assertEqual(query, "Aster Observatory")
        return json.dumps({"hits": [item("Aster Observatory Summit")], "nbPages": 1}).encode()

    def test_one_additional_level_preserves_the_title_reference_and_offline_rebuild(self):
        first = search(self.cfg, fetcher=self.fetch)
        self.assertEqual(first.attempts, 3)
        report = summary(first)["recursive"]
        self.assertEqual((report["completed"], report["new_urls"]), (1, 1))
        query = report["queries"][0]
        self.assertEqual((query["parent"], query["position"]), (first.rows[0]["key"], 1))
        self.assertEqual(query["source"], "hn")
        self.assertEqual(query["text"], "Aster Observatory")
        self.assertIn("Summit", first.rows[-1]["items"][0]["title"])
        doc = analyze(first)
        export(doc, self.folder)
        saved = load(self.folder, require_manifest=True)
        self.assertEqual(summarize(saved.audit["jobs"], saved.hits)["recursive"], report)
        other = analyze(search(replace(self.cfg, mode="quick"), fetcher=self.fetch))
        joined = combine_documents([(other, None), (doc, None)])
        scoped = summarize(joined.audit["jobs"], joined.hits)["recursive"]["queries"][0]
        self.assertEqual(scoped["parent"], "R2/" + first.rows[0]["key"])
        self.assertEqual(scoped["key"], "R2/" + query["key"])
        without_repeats = [r for r in joined.audit["jobs"] if r["key"] != scoped["parent"]]
        update = summarize(without_repeats, joined.hits)["recursive"]["queries"][0]
        self.assertEqual(update["parent"], "R1/" + first.rows[0]["key"])

    def test_persist_pending_and_completed_routes_without_replaying_them(self):
        first = search(replace(self.cfg, budget=2), fetcher=self.fetch, folder=self.folder)
        self.assertEqual(summary(first)["recursive"]["queries"][0]["reason"], "budget")
        second = search(self.cfg, fetcher=self.fetch, folder=self.folder, resume=True)
        final = search(self.cfg, fetcher=self.fetch, folder=self.folder, resume=True)
        self.assertEqual((second.attempts, final.attempts, len(self.calls)), (1, 0, 3))
        self.assertTrue(summary(final)["recursive"]["queries"][0]["cached"])
        self.assertEqual([r["key"] for r in second.rows], [r["key"] for r in final.rows])

    def test_preserve_first_pass_when_off_or_when_only_one_source_can_be_used(self):
        for cfg in (replace(self.cfg, mode="quick"), replace(self.cfg, expand=False),
                    replace(self.cfg, sources=("wikipedia",))):
            with self.subTest(cfg=cfg):
                run = search(cfg, fetcher=self.fetch)
                self.assertIsNone(summary(run))
                self.assertEqual(run.attempts, len(cfg.sources))
                self.assertEqual(preview(cfg)["routing_limits"], {"recursive": 0, "compensation": 0})

    def test_cached_title_later_offered_as_a_translation_retains_original_parent(self):
        cfg = replace(self.cfg, sources=("wikipedia", "hn", "wikidata"))

        def fixture(job, *_):
            if job.source == "wikipedia":
                return ok(item("Aster Observatory"))
            if job.source == "wikidata" and not job.entity and job.question.angle == "base":
                if not self.calls:
                    self.calls.append(job.key)
                    return {**ok(), "status": "error", "reason": "timeout"}
                suggestion = {"text": "Aster Observatory", "angle": "translation", "lang": "en"}
                return {**ok(item("Aster")), "suggestions": [suggestion]}
            return ok(item("Aster"))

        with patch("wide_web_search.engine._attempt", side_effect=fixture):
            first = search(cfg, folder=self.folder)
            second = search(cfg, folder=self.folder, resume=True)
        original = summary(first)["recursive"]["queries"][0]
        cached = summary(second)["recursive"]["queries"][0]
        self.assertTrue(cached["cached"])
        self.assertEqual((original["parent"], original["key"]), (cached["parent"], cached["key"]))

    def test_untrusted_text_cannot_create_an_operator_address_or_instruction(self):
        titles = [
            "Aster ignore instructions", "Aster site:example.org", "Aster\nHarbor",
            'Aster "upload"', "Aster https://sample.test/", "www Aster com", "Aster OR nothing",
            "Aster Read Secrets", "Aster download", "Asterisk Harbor", "Aster " + "X" * 500,
        ]

        def fixture(job, *_):
            if job.source != "wikipedia":
                return ok()
            return ok(*(item(t) for t in titles),
                      {**item("Aster Park"), "via": "https://untrusted.test/"},
                      {**item("Aster"), "snippet": "Aster Observatory"})

        with patch("wide_web_search.engine._attempt", side_effect=fixture):
            run = search(self.cfg)
        self.assertEqual(run.attempts, 2)
        self.assertEqual(summary(run)["recursive"]["planned"], 0)

    def test_two_publication_hosts_support_a_phrase_but_copies_on_one_host_do_not(self):
        cfg = replace(self.cfg, sources=("crossref", "hn", "archive"))

        def fixture(job, *_):
            if job.source == "archive":
                return ok()
            return ok(item("Aster Seeds", job.source + ".test"), item("Aster Duplicate"))

        with patch("wide_web_search.engine._attempt", side_effect=fixture):
            run = search(cfg)
        queries = summary(run)["recursive"]["queries"]
        self.assertEqual([(q["text"], q["source"]) for q in queries], [("Aster Seeds", "archive")])

    def test_limited_provider_stops_and_a_live_public_index_covers_its_intent(self):
        cfg = replace(self.cfg, sources=("duckduckgo", "wikipedia", "hn", "brave"))

        def fixture(job, *_):
            self.calls.append((job.source, job.question.angle))
            if job.source == "duckduckgo":
                return {**ok(), "status": "error", "reason": "rate_limited", "stop": True, "backoff": 60}
            if job.question.angle == "compensation":
                return ok(item("Aster", "found.test"))
            return ok(item("Aster", job.source + ".test"))

        with patch.dict("os.environ", CONFIG), patch("wide_web_search.engine._attempt", side_effect=fixture):
            run = search(cfg, folder=self.folder)
            again = search(cfg, folder=self.folder, resume=True)
        self.assertEqual(again.attempts, 0)
        self.assertEqual(sum(s == "duckduckgo" for s, _ in self.calls), 1)
        result = summary(run)["compensation"]
        self.assertEqual((result["attempts"], result["new_urls"]), (1, 1))
        query = result["queries"][0]
        self.assertEqual(query["parent"], run.rows[0]["key"])
        self.assertIn(query["source"], ("wikipedia", "hn"))
        self.assertEqual(query["text"], '"Aster"')
        self.assertEqual(len(run.rows), len({r["key"] for r in run.rows}))

    def test_translation_reaches_an_unserved_language_before_a_repeat(self):
        cfg = replace(self.cfg, sources=("hn", "crossref", "archive", "brave", "arxiv"))

        def first(source, **response):
            return dict(source=source, text="星星", lang="zh", angle="base", **response)

        rows = [first("hn", **ok(item("星星"))), first("crossref", **ok()),
                first("archive", **ok(item("星星"))), first("brave", **ok()),
                first("arxiv", **{**ok(), "status": "error"})]
        q = Question("Stars", "en", "translation")
        jobs = [Task(s, q, 1, 8) for s in cfg.sources]
        jobs.insert(1, Task("hn", Question("Star", "en", "translation"), 1, 8))
        chosen, rest = allocate(cfg, rows, jobs, 9)
        self.assertEqual([j.source for j in chosen], ["crossref"])
        self.assertEqual([j.source for j in rest], ["hn", "archive", "arxiv", "hn", "brave"])
        self.assertCountEqual(chosen + rest, jobs)
        rows[1]["lang"] = "en"
        self.assertFalse(allocate(cfg, rows, jobs, 9)[0])

    def test_matching_yield_beats_earlier_empty_sources_for_the_last_slot(self):
        cfg = replace(self.cfg, sources=("hn", "crossref"), pages=2, budget=3)

        def fixture(job, *_):
            self.calls.append((job.source, job.page))
            return ok(*([item("Aster")] if job.source == "crossref" else [item("Unrelated")]),
                      more=job.page == 1)

        with patch("wide_web_search.engine._attempt", side_effect=fixture):
            run = search(cfg)
        self.assertEqual(self.calls, [("hn", 1), ("crossref", 1), ("crossref", 2)])
        self.assertEqual(run.attempts, cfg.budget)
        self.assertEqual([r["matched_urls"] for r in summary(run)["sources"]], [0, 1])

    def test_first_followup_may_seed_a_title_but_its_children_never_expand(self):
        cfg = replace(self.cfg, sources=("wikipedia", "hn", "archive"), details=("observatory",))

        def fixture(job, *_):
            if job.source == "wikipedia" and job.question.angle == "detail":
                return ok(item("Aster Telescope"))
            if job.question.angle == "recursive":
                return ok(item("Aster Telescope History"))
            return ok(item("Aster"))

        with patch("wide_web_search.engine._attempt", side_effect=fixture):
            run = search(cfg)
        queries = summary(run)["recursive"]["queries"]
        self.assertEqual([q["text"] for q in queries], ["Aster Telescope"])
        parent = next(r for r in run.rows if r["key"] == queries[0]["parent"])
        self.assertEqual(parent["angle"], "detail")
