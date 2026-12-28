"""Offline checks for service ordering, rate limits and large plans."""

from __future__ import annotations

import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Lock
from unittest.mock import patch

from wide_web_search import engine
from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.planner import angles, seeds, tasks


def empty(job, *_):
    return dict(status="empty", reason="", items=[], fetched_at="2024-01-01", more=False)


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        # All requests are synthetic. No credentials or network access needed.
        for stub in (
            patch.dict(SOURCES, {k: replace(v, interval=0) for k, v in SOURCES.items()}),
            patch.object(engine, "configured", return_value=True),
        ):
            stub.start()
            self.addCleanup(stub.stop)

    def test_earlier_exhaustion_survives_a_later_rate_limit_on_the_same_service(self):
        cfg = settings(
            "Webb", mode="quick", sources=["crossref"], pages=4,
            since="2024-01-01", until="2024-01-01",
        )

        def limited(job, *_):
            if not job.window:
                return empty(job)
            return {**empty(job), "status": "error", "stop": True, "reason": "rate_limited"}

        with patch.object(engine, "_attempt", new=limited):
            run = engine.search(cfg)
        self.assertEqual(run.attempts, 2)
        doc = analyze(run)
        for row in run.rows:
            if not row.get("window") and row["page"] > 1:
                self.assertEqual(row["reason"], "no_more")
        self.assertEqual(len(doc.audit["unresolved_jobs"]), 4)
        self.assertEqual(doc.audit["date_search"]["status"], {"unchecked": 1})

    def test_each_service_is_serial_and_different_services_can_make_progress(self):
        cfg = settings(
            "Moon", mode="quick", expand=False, workers=4,
            sources=["wiki-links", "wikipedia", "brave", "brave-news"],
        )
        groups = {"wiki-links": "wiki", "wikipedia": "wiki", "brave": "web", "brave-news": "web"}
        pending = set()
        calls = Counter()
        lock, rendezvous = Lock(), Barrier(2, timeout=5)

        def attempt(job, *_):
            group = groups[job.source]
            with lock:
                self.assertNotIn(group, pending)
                pending.add(group)
                calls[job.source] += 1
            rendezvous.wait()
            with lock:
                pending.remove(group)
            return empty(job)

        with patch.object(engine, "_attempt", new=attempt):
            run = engine.search(cfg)
        self.assertEqual(run.attempts, 4)
        self.assertEqual(calls, Counter(cfg.sources))

    def test_retry_keeps_its_place_before_a_later_request_to_the_same_service(self):
        cfg = settings(
            "Moon", mode="quick", sources=["hn", "crossref"], aliases=["Luna"],
            budget=5, retries=1, workers=1,
        )
        order = []

        def attempt(job, *_):
            order.append((job.source, job.question.text))
            if len(order) == 1:
                return {**empty(job), "status": "error", "reason": "timeout", "retryable": True}
            return empty(job)

        now = [10.0]

        def advance(delay):
            now[0] += delay

        with patch.object(engine, "_attempt", new=attempt), patch.object(engine, "time") as clk:
            clk.monotonic.side_effect = lambda: now[0]
            clk.time.side_effect = lambda: now[0]
            clk.sleep.side_effect = advance
            run = engine.search(cfg)
        self.assertEqual([q for s, q in order if s == "hn"], ["Moon", "Moon", "Luna"])
        self.assertEqual([s for s, q in order[:3]], ["hn", "crossref", "crossref"])
        self.assertEqual(run.rows[0]["attempts"], 2)
        self.assertEqual(run.rows[0]["previous_failure"]["reason"], "timeout")
        self.assertEqual(run.attempts, 5)
        self.assertEqual(now[0], 11.0)

    def test_one_worker_does_not_recheck_the_entire_plan_for_each_attempt(self):
        cfg = settings(
            "Webb", mode="quick", sources=["crossref", "hn", "arxiv"],
            aliases=["JWST", "韦布望远镜"], pages=4, workers=1, budget=90,
            date_windows="day", since="2024-02-01", until="2024-03-03",
        )
        terms = seeds(cfg)
        jobs = tasks(cfg, terms, angles(cfg, terms))
        self.assertGreater(len(jobs), 1000)
        scheduler = engine.Scheduler(cfg, None, None, None)
        with (
            patch.object(scheduler, "blocker", wraps=scheduler.blocker) as blockers,
            patch.object(engine, "_attempt", new=empty),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            scheduler.phase(jobs, pool)
        self.assertEqual(scheduler.used, cfg.budget)
        self.assertEqual(blockers.call_count, len(jobs))
        self.assertEqual(len(scheduler.rows), len(jobs))
        self.assertEqual(
            [k for k, row in scheduler.rows.items() if row["attempts"]],
            [j.key for j in jobs[:cfg.budget]],
        )
