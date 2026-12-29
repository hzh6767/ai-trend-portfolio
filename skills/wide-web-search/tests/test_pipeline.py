"""Deterministic checks for overlapping independent search stages."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import patch

from wide_web_search import engine
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.model import Question, Task, utc


def result(*items):
    return dict(status="ok" if items else "empty", items=list(items), reason="", fetched_at=utc())


class PipelineTests(unittest.TestCase):
    def setUp(self):
        zero = patch.dict(SOURCES, {k: replace(v, interval=0) for k, v in SOURCES.items()})
        zero.start()
        self.addCleanup(zero.stop)

    def test_website_can_finish_while_another_index_is_pending_and_replays_once(self):
        cfg = settings("River", mode="quick", sources=["hn", "wikidata"], retries=0, workers=2)
        found = Event()

        def attempt(job, *_):
            if job.source == "hn":
                self.assertTrue(found.wait(3))
            elif job.entity:
                found.set()
                # A third-party website cannot seed another entity request.
                return result({"url": "https://www.wikidata.org/wiki/Q9", "title": "Other"})
            else:
                return result({"url": "https://www.wikidata.org/wiki/Q1", "title": "River"})
            return result()

        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "_attempt", new=attempt):
            folder = Path(tmp) / "run"
            first = engine.search(cfg, folder=folder)
            replay = engine.search(cfg, folder=folder, resume=True)
        self.assertEqual((first.attempts, replay.attempts), (3, 0))
        self.assertEqual([r["key"] for r in first.rows], [r["key"] for r in replay.rows])
        self.assertEqual([r["angle"] for r in first.rows], ["base", "base", "website"])

    def test_slow_lookahead_does_not_hold_up_routing_or_repeat(self):
        cfg = settings("River", sources=["hn", "arxiv", "archive"], workers=2, retries=0, budget=3)
        a, b, c = [Task(source, Question("River", "en", "base"), 1, 5) for source in cfg.sources]
        started, release = Event(), Event()

        def attempt(job, *_):
            if job == a:
                self.assertTrue(started.wait(3))
            elif job == b:
                started.set()
                self.assertTrue(release.wait(3))
            else:
                release.set()
            return result()

        scheduler = engine.Scheduler(cfg, None, None, None)
        with patch.object(engine, "_attempt", new=attempt), ThreadPoolExecutor(2) as pool:
            scheduler.phase([a], pool, ahead=lambda: [b], reserve=1)
            self.assertEqual(set(scheduler.rows), {a.key})
            scheduler.phase([c, b], pool)
        self.assertEqual(scheduler.used, 3)
        self.assertEqual(len(scheduler.rows), 3)
        self.assertFalse(scheduler.active)

    def test_occupied_service_keeps_its_route_ahead_of_lower_priority_requests(self):
        cfg = settings("River", sources=["hn", "archive"], workers=2, retries=0, budget=2)
        prior = Task("hn", Question("River", "en", "base"), 1, 5)
        route = Task("hn", Question("River Basin", "en", "recursive"), 1, 5)
        other = Task("archive", Question("River", "en", "recent"), 1, 5)
        scheduler = engine.Scheduler(cfg, None, None, None)
        with patch.object(engine, "_attempt", return_value=result()), ThreadPoolExecutor(2) as pool:
            scheduler.submit(prior, pool, engine.time.monotonic())
            scheduler.phase([route, prior, other], pool)
        self.assertEqual(scheduler.rows[route.key]["attempts"], 1)
        self.assertEqual(scheduler.rows[other.key]["reason"], "budget")

    def test_spare_worker_cannot_spend_reserved_retry_or_route_budget(self):
        cfg = settings("River", sources=["hn", "arxiv"], workers=2, retries=1, budget=4)
        a, b = [Task(source, Question("River", "en", "base"), 1, 5) for source in cfg.sources]
        scheduler = engine.Scheduler(cfg, None, None, None)
        with patch.object(engine, "_attempt", return_value=result()), ThreadPoolExecutor(2) as pool:
            scheduler.phase([a], pool, ahead=lambda: [b], reserve=1)
        self.assertEqual(scheduler.used, 1)

    def test_metadata_queries_start_in_first_wave_only_when_budget_allows(self):
        sources = ["wikipedia", "archive", "hn", "datacite", "crossref"]
        cfg = settings("River", mode="quick", sources=sources, retries=0, workers=3, deadline=30)
        order = []

        class RecordingPool(ThreadPoolExecutor):
            def submit(self, fn, job, *args):
                order.append(job.source)
                return super().submit(fn, job, *args)

        with patch.object(engine, "_attempt", return_value=result()), patch.object(
            engine, "ThreadPoolExecutor", RecordingPool
        ):
            first = engine.search(cfg)
            self.assertEqual(order[:3], ["wikipedia", "datacite", "crossref"])
            self.assertEqual([r["source"] for r in first.rows], sources)
            order.clear()
            engine.search(replace(cfg, budget=3))
            self.assertEqual(order, sources[:3])
