"""Native script, title misses and ambiguous second-language names."""

from dataclasses import replace
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

from wide_web_search import adaptive, planner, routing
from wide_web_search.catalog import settings
from wide_web_search.endpoints import request_for
from wide_web_search.model import Question, Task

PAGE = "https://zh.wikipedia.org/wiki/Example"


def row(task, *titles, status=None):
    items = [
        {"title": name, "url": f"https://{task.source}.example/{i}"}
        for i, name in enumerate(titles)
    ]
    return dict(task.dump(), items=items, status=status or ("ok" if titles else "empty"))


def query(cfg, task):
    return parse_qs(urlsplit(request_for(task, cfg.languages).url).query)["q"][0]


class ChineseRetrieval(TestCase):
    def setUp(self):
        self.cfg = settings(
            "金星观测", sources=["wikidata", "wikipedia", "mwmbl", "google-news", "europepmc"]
        )
        self.q = planner.seeds(self.cfg)[0]
        self.news = Task("google-news", self.q, 1, 8)
        self.alt = Question("金星觀測", "zh", "script_variant", PAGE)
        self.trans = Question("Venus observations", "en", "translation", PAGE)

    def test_empty_native_title_retries_only_as_a_literal_phrase(self):
        cfg = replace(self.cfg, sources=("google-news",))
        proposed = adaptive.propose(cfg, [row(self.news)], set())
        self.assertEqual(len(proposed), 1)
        self.assertEqual(proposed[0].origin, "title_gap/google-news")
        self.assertEqual(query(cfg, self.news), 'intitle:"金星观测"')
        self.assertEqual(query(cfg, adaptive.task(cfg, proposed[0])), '"金星观测"')
        self.assertFalse(adaptive.propose(cfg, [row(self.news, cfg.topic)], set()))
        self.assertFalse(adaptive.propose(cfg, [row(self.news, status="error")], set()))
        self.assertFalse(adaptive.propose(cfg, [row(self.news)], {"google-news"}))

    def test_never_requote_question_or_user_operator(self):
        for topic in ("如何观测金星", '金星 "观测"', '金星 site:example.org', '金星观测吗'):
            cfg = replace(self.cfg, topic=topic, sources=("google-news",))
            task = replace(self.news, question=replace(self.q, text=topic))
            self.assertEqual(query(cfg, task), topic)
            probes = adaptive.propose(cfg, [row(task)], set())
            self.assertFalse(any(q.origin.startswith("title_gap/") for q in probes))

    def allocate(self, labels, *names):
        rows = [
            row(Task(s, self.q, 1, 8), *(labels if s == "wikidata" else [self.cfg.topic]))
            for s in self.cfg.sources
        ]
        jobs = [Task(s, q, 1, 8) for s in self.cfg.sources for q in names]
        first, later = routing.allocate(self.cfg, rows, jobs, 12)
        self.assertCountEqual(first + later, jobs)
        return first, later

    def test_catalog_conflict_keeps_specialist_queries_and_defers_broad_feeds(self):
        first, later = self.allocate(
            ["金星观测记录", "金星观测史", "Venus observations"], self.alt, self.trans
        )
        self.assertEqual({j.source for j in first}, {"europepmc", "wikipedia"})
        self.assertEqual(later[0], replace(self.news, question=self.alt))
        self.assertEqual({j.source for j in later[-2:]}, {"mwmbl", "google-news"})
        first, _ = self.allocate(["Venus observations"], self.alt, self.trans)
        self.assertIn("mwmbl", [j.source for j in first])
        self.assertIn("google-news", [j.source for j in first])

    def test_competing_translations_do_not_trigger_single_site_prefixed_name(self):
        second = Question(
            "The Venus observations", "en", "translation", "https://www.wikidata.org/wiki/Q5"
        )
        first, later = self.allocate([], self.trans, second, self.alt)
        seed = [Task(s, self.q, 1, 8) for s in self.cfg.sources]
        rows = [row(t, self.q.text) for t in seed]
        parent = Task("wikipedia", self.trans, 1, 8)
        rows.append(row(
            parent, "North Venus observations", "北方金星觀測", "Venus observations history"
        ))
        rows.append(row(replace(self.news, question=self.alt), self.alt.text))
        chosen = routing.route(self.cfg, rows, seed + first + later, set(), [], None, 0)
        self.assertEqual([j.question.text for j in chosen], ["Venus observations history"])
