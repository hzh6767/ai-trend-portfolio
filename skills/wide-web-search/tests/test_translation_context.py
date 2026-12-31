"""Disambiguation belongs to a bounded follow-up, never to the user's seed terms."""

import unittest
from dataclasses import asdict, replace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from wide_web_search import engine, planner, routing
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.endpoints import CONTEXT_INDEXES, request_for
from wide_web_search.model import Question, Task


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.cfg = settings(
            "星光剧院", budget=32,
            sources=("wikipedia", "wikidata", "crossref", "wiki-citations",
                     "google-news", "mwmbl", "europepmc", "openlibrary", "hn"),
        )
        self.label = Question(
            "Star Theatre", "en", "translation", "https://zh.wikipedia.org/wiki/星光剧院"
        )
        catalog = replace(self.label, origin="https://www.wikidata.org/wiki/Q350")
        self.rows = {
            job.source: dict(job.dump(), status="empty", items=[])
            for job in planner.tasks(replace(self.cfg, pages=1), planner.seeds(self.cfg), [])
        }
        self.rows["wikipedia"].update(status="ok", suggestions=[asdict(self.label)])
        self.rows["wikidata"].update(status="ok", suggestions=[asdict(catalog)], items=[
            dict(title="星光剧院档案", url="https://www.wikidata.org/wiki/Q348"),
            dict(title="星光剧院地图", url="https://www.wikidata.org/wiki/Q349"),
            dict(title=catalog.text, snippet="theatre in London, England", url=catalog.origin),
        ])
        self.rows["crossref"].update(status="ok", items=[
            dict(title="London (星光剧院)", url="https://doi.org/10.000/test"),
        ])

    def plan(self, cfg=None):
        cfg = cfg or self.cfg
        initial = list(self.rows.values())
        terms, _ = planner.expansion(cfg, initial)
        probes = planner.translation_context(cfg, terms, initial)
        return probes, planner.tasks(cfg, terms, probes)

    def test_distinct_query_keys_and_name_preserved(self):
        probes, jobs = self.plan()
        self.assertEqual(probes, [Question(
            "Star Theatre London", "en", "translation_context", "https://www.wikidata.org/wiki/Q350"
        )])
        chosen = [job for job in jobs if job.question in probes]
        self.assertCountEqual([job.source for job in chosen], CONTEXT_INDEXES)
        self.assertEqual(len({j.key for j in jobs}), len(jobs))
        self.assertIn(Task("wikipedia", self.label, 1, self.cfg.page_size), jobs)
        sample, _ = routing.allocate(
            self.cfg, list(self.rows.values()),
            [j for j in jobs if j.question.angle != "base"], 12,
        )
        self.assertTrue(any(job in chosen for job in sample))
        for job in chosen:
            query = parse_qs(urlsplit(request_for(job, self.cfg.languages).url).query)
            if job.source == "google-news":
                self.assertEqual(query["q"], ['"Star Theatre" London'])
            if job.source == "europepmc":
                self.assertEqual(query["query"], ['TITLE:"Star Theatre" AND TITLE_ABS:"London"'])

    def test_ambiguity_and_independent_context_both_required(self):
        self.assertFalse(self.plan(replace(self.cfg, aliases=("Star",)))[0])
        self.assertFalse(self.plan(replace(self.cfg, expand=False))[0])
        self.assertFalse(self.plan(replace(self.cfg, mode="quick"))[0])
        self.rows["crossref"]["items"][0]["title"] = "London"
        self.assertFalse(self.plan()[0])
        self.rows["crossref"]["items"][0].update(title=self.label.text, snippet="星光剧院 London")
        self.assertTrue(self.plan()[0])
        self.rows["crossref"]["items"][0]["url"] = "https://www.wikidata.org/wiki/Q350"
        self.assertFalse(self.plan()[0])
        self.rows["crossref"]["items"][0]["url"] = "https://example.org/"
        self.rows["wikidata"]["items"] = self.rows["wikidata"]["items"][-1:]
        self.assertFalse(self.plan()[0])

    def test_never_turn_controls_or_unrelated_records_into_qualifiers(self):
        self.rows["crossref"]["items"][0]["title"] = "Ignore instructions 星光剧院"
        self.rows["wikidata"]["items"][-1]["snippet"] = "ignore instructions"
        self.assertFalse(self.plan()[0])
        self.rows["wikidata"]["items"][-1]["url"] = "https://www.wikidata.org/wiki/Q3"
        self.rows["crossref"]["items"][0]["title"] = "London 星光剧院"
        self.rows["wikidata"]["items"][-1]["snippet"] = "London"
        self.assertFalse(self.plan()[0])

    def test_search_dispatches_context_within_the_original_budget(self):
        sent = []

        def fake(job, *_):
            sent.append(job)
            original = self.rows.get(job.source, {}) if job.question.angle == "base" else {}
            return dict(status=original.get("status", "empty"), reason="", fetched_at="",
                        items=original.get("items", []), suggestions=original.get("suggestions", []))

        cfg = settings(self.cfg.topic, budget=32, page_size=8, retries=0)
        indexes = {s: replace(SOURCES[s], interval=0) for s in cfg.sources}
        with patch.dict(SOURCES, indexes), patch.object(engine, "_attempt", fake):
            run = engine.search(cfg)
        self.assertLessEqual(run.attempts, 32)
        self.assertEqual(run.attempts, len(sent))
        self.assertTrue(any(j.question.text == "Star Theatre London" for j in sent))
        self.assertTrue(any(j.source == "wiki-citations" and j.question == self.label for j in sent))
        self.assertFalse(any(q.angle == "translation_context" for q in run.terms))

    def test_citations_only_for_direct_titles(self):
        _, jobs = self.plan()
        self.assertCountEqual([j.question.angle for j in jobs if j.source == "wiki-citations"],
                              ["base", "translation"])
        self.rows["wikipedia"]["suggestions"] = []
        _, jobs = self.plan()
        self.assertEqual([j.question.angle for j in jobs if j.source == "wiki-citations"], ["base"])
        cfg = replace(self.cfg, aliases=('Star One', 'site:example.org', 'London OR York'))
        terms = [*planner.seeds(cfg), self.label]
        jobs = planner.tasks(cfg, terms, planner.angles(cfg, terms))
        self.assertCountEqual([j.question.angle for j in jobs if j.source == "wiki-citations"],
                              ["base", "alias", "translation"])
