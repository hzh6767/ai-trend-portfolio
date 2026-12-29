"""Cross-language coverage under the existing request cap."""

import unittest
from unittest.mock import patch

from wide_web_search import adaptive, planner, routing
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.model import Question, Source, Task


def survey(cfg, urls):
    base = Question(cfg.topic, cfg.languages[0], "base")
    jobs = [Task(s, base, 1, cfg.page_size) for s in cfg.sources]
    rows = []
    for job in jobs:
        entries = urls.get(job.source)
        status = "error" if entries is None else "ok" if entries else "empty"
        items = [{"title": cfg.topic, "url": url} for url in entries or []]
        rows.append(dict(job.dump(), items=items, status=status))
    return jobs, rows


class LongTailTests(unittest.TestCase):
    def test_no_quoted_replay_on_a_news_feed_after_a_failure(self):
        cfg = settings("Aster", sources=["google-news", "duckduckgo"])
        jobs, rows = survey(cfg, {"google-news": ["https://news.google.com/rss/articles/example"]})
        self.assertEqual(routing.route(cfg, rows, jobs, set(), [], None, 0), [])

    def test_broad_coverage_does_not_trigger_a_generic_review_or_quoted_repeat(self):
        cfg = settings("Aster", sources=["wikipedia", "hn", "google-news", "duckduckgo"])
        jobs, rows = survey(cfg, {
            "google-news": ["https://news.google.com/rss/articles/example"],
            "wikipedia": ["https://en.wikipedia.org/wiki/Aster"], "hn": ["https://lab.test/"],
        })
        self.assertFalse(any(q.origin.startswith("source_error/") for q in adaptive.propose(cfg, rows, set())))
        self.assertFalse(any(q.origin.endswith("/google-news") for q in adaptive.propose(cfg, rows, set())))
        self.assertEqual(routing.route(cfg, rows, jobs, set(), [], None, 0), [])
        # A specific unresolved question still deserves another provider.
        detail = Task("duckduckgo", Question("Aster experiment", "en", "detail"), 1, 10)
        rows.append(dict(detail.dump(), status="error", items=[]))
        chosen = routing.route(cfg, rows, [*jobs, detail], set(), [], None, 0)
        self.assertEqual([j.question.text for j in chosen], ["Aster experiment"])

    def test_try_language_specific_editions_and_distinct_categories(self):
        cfg = settings("Aster", sources=["wikipedia", "wikiquote", "wiki-links", "google-news"])
        _, rows = survey(cfg, {s: ["https://shared.test/"] for s in cfg.sources})
        translated = Question("紫菀", "zh", "translation", "https://en.wikipedia.org/wiki/Aster")
        jobs = [Task(s, translated, 1, 8) for s in cfg.sources]
        first, pending = routing.allocate(cfg, rows, jobs, 9)
        self.assertEqual({j.source for j in first}, {"wikipedia", "wiki-links", "google-news"})
        self.assertCountEqual(first + pending, jobs)
        self.assertEqual([j.source for j in pending], ["wikiquote"])

    def test_exclusive_hosts_win_over_repeated_urls(self):
        cfg = settings("Aster", sources=["archive", "hn", "crossref"])
        jobs, rows = survey(cfg, {
            "archive": ["https://same.test/1", "https://same.test/2"],
            "hn": ["https://different.test/1"], "crossref": ["https://same.test/1"],
        })
        pages = [Task(j.source, j.question, 2, j.size) for j in jobs]
        first, pending = routing.allocate(cfg, rows, pages, 1)
        self.assertFalse(first)
        self.assertEqual(pending[0].source, "hn")
        self.assertCountEqual(pending, pages)

    @patch.dict(SOURCES, {"mwmbl": Source("Mwmbl", "web", pages=False),
                          "europepmc": Source("Europe PMC", "papers", pages=False)})
    def test_exact_english_names_unlock_additional_indexes_without_suffixes(self):
        cfg = settings("紫菀", sources=["wikipedia", "mwmbl", "europepmc"], mode="exhaustive")
        _, rows = survey(cfg, {s: [] for s in cfg.sources})
        translated = Question("Aster", "en", "translation", "https://zh.wikipedia.org/wiki/example")
        terms = [*planner.seeds(cfg), translated]
        jobs = planner.tasks(cfg, terms, planner.angles(cfg, terms))
        for name in ("mwmbl", "europepmc"):
            self.assertEqual([j.question.text for j in jobs if j.source == name], ["紫菀", "Aster"])
        later = [j for j in jobs if j.question.angle == "translation"]
        first, _ = routing.allocate(cfg, rows, later, 6)
        self.assertEqual({j.source for j in first}, {"mwmbl", "europepmc"})
