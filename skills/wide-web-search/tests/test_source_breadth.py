"""Budget-neutral opportunities for direct publisher hosts."""

from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from wide_web_search import adaptive, engine, routing
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.model import Question, Task, utc


def answer(job, *hosts, more=False, title=None):
    items = [
        {"url": f"https://{host}.test/{i}", "title": title or job.question.text}
        for i, host in enumerate(hosts)
    ]
    return dict(job.dump(), items=items, status="ok" if items else "empty", more=more)


class SourceBreadth(TestCase):
    def test_second_page_requires_diverse_matches_on_this_exact_parent(self):
        cfg = settings("Juniper", sources=["hn", "wiby"], aliases=["Juniperus"])
        seed = Task("hn", Question("Juniper", "en", "base"), 1, 8)
        alias = Task("hn", Question("Juniperus", "en", "alias"), 1, 8)
        web = replace(seed, source="wiby")
        generic = replace(web, question=Question("Juniper official report", "en", "primary"))
        next_page = replace(seed, page=2)
        fixed = [answer(alias, "first", "second", more=True), answer(web, "site")]
        for response, preferred in [
            (answer(seed, "a", "b", more=True), next_page),
            (answer(seed, "a", "b", more=False), generic),
            (answer(seed, "a", "a", more=True), generic),
            (answer(seed, "a", "b", more=True, title="Juniperus"), generic),
        ]:
            first, rest = routing.allocate(cfg, fixed + [response], [generic, next_page], 1)
            self.assertEqual(first, [])
            self.assertCountEqual(rest, [generic, next_page])
            self.assertEqual(rest[0], preferred)

    def test_exact_translation_precedes_second_automatic_lead_on_one_index(self):
        cfg = settings("雪松", sources=["wikinews", "wikipedia", "hn", "mwmbl", "europepmc"])
        seed = Question("雪松", "zh", "base")
        translated = Question("Cedar", "en", "translation", "https://zh.wikipedia.org/wiki/Cedar")
        leads = [
            Task("wikinews", Question(f'雪松 "{n}m"', "zh", "lead"), 1, 8) for n in [5, 8]
        ]
        rows = [answer(Task(s, seed, 1, 8)) for s in cfg.sources]
        jobs = leads + [Task(s, translated, 1, 8) for s in cfg.sources]
        first, rest = routing.allocate(cfg, rows, jobs, 9)
        self.assertEqual(first[0], leads[0])
        self.assertEqual({j.source for j in first[1:]}, {"mwmbl", "hn", "europepmc"})
        self.assertIn(leads[1], rest)
        self.assertCountEqual(first + rest, jobs)

    def test_ambiguous_bare_names_yield_to_qualified_search_on_same_index(self):
        cfg = settings("白宫博物馆", sources=["mwmbl", "wikipedia", "google-news", "europepmc"])
        rows = [
            answer(Task(s, Question(cfg.topic, "zh", "base"), 1, 8), "site")
            for s in cfg.sources
        ]
        original = Question(
            "White Museum", "en", "translation", "https://www.wikidata.org/wiki/Q90"
        )
        variant = replace(original, text="The White Museum")
        qualified = replace(original, text="White Museum Paris", angle="translation_context")
        jobs = [Task(s, q, 1, 8) for s in cfg.sources for q in (original, variant)]
        jobs += [Task(s, qualified, 1, 8) for s in cfg.sources if s != "wikipedia"]
        first, rest = routing.allocate(cfg, rows, jobs, 12)
        self.assertEqual(len(first), 4)
        self.assertTrue(all(j.source == "wikipedia" or j.question == qualified for j in first))
        self.assertCountEqual(first + rest, jobs)

    def test_named_web_index_takes_a_literal_subtopic_but_no_failed_query(self):
        cfg = settings("Juniper", sources=["wikipedia", "mwmbl", "duckduckgo"])
        plan = [Task(s, Question(cfg.topic, "en", "base"), 1, 8) for s in cfg.sources]
        rows = [
            answer(plan[0], "wiki", title="Juniper woodland"),
            answer(plan[1], "first", "second"),
            dict(answer(plan[2]), status="error"),
        ]
        chosen = routing.route(cfg, rows, plan, set(), [], None, 0)
        subtopics = [j for j in chosen if j.question.angle == "recursive"]
        self.assertEqual([(j.source, j.question.text) for j in subtopics],
                         [("mwmbl", "Juniper woodland")])
        self.assertFalse(any(j.source == "mwmbl" and j.question.angle == "compensation"
                             for j in chosen))
        excluded = routing.route(cfg, rows, plan, {"mwmbl"}, [], None, 0)
        self.assertFalse(any(j.source == "mwmbl" for j in excluded))

    def test_broad_survey_does_not_probe_an_archive_for_an_official_site(self):
        cfg = settings("雪松", sources=["wikidata", "wikipedia", "google-news", "archive"])
        rows = [
            answer(Task(s, Question(cfg.topic, "zh", "base"), 1, 8), "example")
            for s in cfg.sources
        ]
        self.assertEqual(adaptive.propose(cfg, rows, set()), [])

    def test_direct_article_bibliography_precedes_uncertain_feeds_and_unlabeled_links(self):
        cfg = settings("白宫博物馆", sources=["wiki-links", "wiki-citations", "mwmbl", "wikipedia"])
        rows = [
            answer(Task(s, Question(cfg.topic, "zh", "base"), 1, 8), "site")
            for s in cfg.sources if s != "wiki-citations"
        ]
        original = Question(
            "White Museum", "en", "translation", "https://zh.wikipedia.org/wiki/Example"
        )
        variant = replace(original, text="The White Museum")
        jobs = [Task(s, original, 1, 8) for s in cfg.sources] + [Task("wikipedia", variant, 1, 8)]
        first, rest = routing.allocate(cfg, rows, jobs, 3)
        self.assertEqual([j.source for j in first], ["wiki-citations"])
        self.assertEqual(rest[-1].source, "mwmbl")
        self.assertCountEqual(first + rest, jobs)

    def test_timeout_falls_back_to_other_indexes_before_duplicate_bibliography(self):
        cfg = settings("雪松", sources=["google-news", "hn", "mwmbl", "wiki-links", "wiki-citations"])
        q = Question("Cedar", "en", "translation", "https://zh.wikipedia.org/wiki/Cedar")
        rows = [answer(Task(s, Question(cfg.topic, "zh", "base"), 1, 8)) for s in cfg.sources]
        rows[0].update(status="error", reason="timeout")
        jobs = [Task(s, q, 1, 8) for s in cfg.sources]
        first, rest = routing.allocate(cfg, rows, jobs, 12)
        self.assertEqual({j.source for j in first}, {"wiki-citations", "mwmbl", "hn"})
        self.assertCountEqual(first + rest, jobs)
        rows[-1].update(status="error", reason="timeout")
        first, rest = routing.allocate(cfg, rows, jobs, 12)
        self.assertEqual({j.source for j in first}, {"wiki-links", "mwmbl", "hn"})
        self.assertCountEqual(first + rest, jobs)

    def test_useful_continuation_replaces_generic_probe_within_one_shared_budget(self):
        cfg = settings("Juniper", sources=["hn", "wiby"], languages=["en"], budget=3,
                       workers=1, retries=0, page_size=2)

        def page(job, *_):
            result = answer(job, "first", "second", more=True, title="Juniper — official")
            if job.page == 2:
                result = answer(job, "third")
            return dict(result, fetched_at=utc(), reason="")

        clocks = {s: replace(SOURCES[s], interval=0) for s in cfg.sources}
        with patch.dict(SOURCES, clocks), patch.object(engine, "_attempt", side_effect=page):
            run = engine.search(cfg)
        self.assertEqual(run.attempts, 3)
        self.assertCountEqual(
            [(r["source"], r["page"]) for r in run.rows if r["attempts"]],
            [("hn", 1), ("wiby", 1), ("hn", 2)],
        )
        self.assertTrue(any(r["angle"] == "primary" and r["reason"] == "budget" for r in run.rows))
