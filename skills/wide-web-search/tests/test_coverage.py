"""Budget distribution and a separate record for every base name and alias."""

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.engine import search
from wide_web_search.model import utc
from wide_web_search.planner import opening_size, preview, seeds, tasks
from wide_web_search.render import export, markdown, web_report
from wide_web_search.summary import summary


def reply(job, *_):
    return {
        "status": "ok",
        "reason": "",
        "fetched_at": utc(),
        "items": [{"url": "https://example.org/" + job.source, "title": "Alpha seen"}],
    }


class Planning(unittest.TestCase):
    def test_every_prefix_covers_distinct_names_and_sources_where_possible(self):
        # 1–13 names across every source count. No network or configured keys.
        for n in range(1, len(SOURCES) + 1):
            for m in range(1, 14):
                names = ["Name" + str(i) for i in range(m)]
                cfg = settings(
                    names[0], aliases=names[1:], mode="quick", sources=list(SOURCES)[:n]
                )
                jobs = tasks(cfg, seeds(cfg), [])
                queries, providers = set(), set()
                self.assertEqual(len({job.key for job in jobs}), m * n)
                self.assertEqual(len(jobs), m * n)
                for pos, job in enumerate(jobs, 1):
                    queries.add(job.question.text)
                    providers.add(job.source)
                    self.assertEqual(len(queries), min(pos, m))
                    self.assertEqual(len(providers), min(pos, n))


class Execution(unittest.TestCase):
    def setUp(self):
        self.cfg = settings(
            "Alpha", aliases=["Beta", "Gamma", "Delta"],
            sources=["duckduckgo", "wikipedia", "hn", "github"],
            budget=4, workers=4, mode="quick", expand=False,
        )
        for name in self.cfg.sources:
            fixture = patch.dict(SOURCES, {name: replace(SOURCES[name], interval=0)})
            fixture.start()
            self.addCleanup(fixture.stop)
        fixture = patch("wide_web_search.engine._attempt", side_effect=reply)
        self.calls = fixture.start()
        self.addCleanup(fixture.stop)

    def test_four_requests_reach_four_names_and_four_sources(self):
        doc = analyze(search(self.cfg))
        table = doc.audit["term_coverage"]
        self.assertEqual([x["text"] for x in table], ["Alpha", "Beta", "Gamma", "Delta"])
        self.assertEqual({(x["completed"], x["planned"]) for x in table}, {(1, 4)})
        self.assertEqual({x["attempts"] for x in table}, {1})
        self.assertEqual({x["urls"] for x in table}, {1})
        self.assertEqual(len({x["sources"][0] for x in table}), 4)
        self.assertEqual(summary(doc)["term_coverage"], table)
        self.assertIn("名称检索记录", markdown(doc))
        self.assertIn("Searches by name", web_report(doc))

    def test_skipped_names_are_not_empty_searches(self):
        self.calls.side_effect = lambda *_: dict(
            status="empty", reason="", items=[], fetched_at=utc()
        )
        doc = analyze(search(replace(self.cfg, budget=2)))
        self.assertEqual(doc.audit["counts"]["terms_empty"], 2)
        self.assertEqual(doc.audit["counts"]["terms_unchecked"], 2)
        codes = {item["code"] for item in doc.audit["gaps"]}
        self.assertTrue({"terms_empty", "terms_unchecked"} <= codes)
        self.assertEqual(self.calls.call_count, 2)

    def test_user_details_sites_and_dates_get_a_turn_before_repeated_alias_lookups(self):
        cfg = replace(
            self.cfg, aliases=("Beta", "Gamma"), details=("unseen",),
            sites=("example.org",), since="2024-01-01", budget=9,
        )
        self.assertEqual(opening_size(cfg), 6)
        self.assertEqual(preview(cfg)["opening_tasks"], 6)
        run = search(cfg)
        self.assertEqual(run.attempts, 9)
        self.assertEqual(len(run.rows), len({j["key"] for j in run.rows}))
        tried = [row["angle"] for row in run.rows if row["status"] == "ok"]
        self.assertEqual(tried.count("detail"), 1)
        self.assertEqual(tried.count("site"), 1)
        self.assertEqual(tried.count("time"), 1)

    def test_early_detail_slot_goes_to_a_missing_phrase(self):
        cfg = replace(
            self.cfg, sources=("hn", "wikipedia", "github"),
            aliases=("Beta", "Gamma"), details=("seen", "unseen"),
        )
        doc = analyze(search(cfg))
        tried = [j["text"] for j in doc.audit["jobs"] if j["status"] == "ok"]
        self.assertEqual(tried, ["Alpha", "Beta", "Gamma", "Alpha unseen"])
        self.assertEqual(self.calls.call_count, cfg.budget)

    def test_resume_counts_successful_pages_separately_and_never_repeats_them(self):
        cfg = replace(
            self.cfg, aliases=("Beta", "Gamma"), details=("unseen",),
            sites=("example.org",), since="2024-01-01", budget=9,
        )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "test"
            first = analyze(search(cfg, folder=folder))
            export(first, folder)
            later = analyze(search(replace(cfg, budget=100), folder=folder, resume=True))
            export(later, folder)
            done = analyze(search(cfg, folder=folder, resume=True))
        keys = [c.args[0].key for c in self.calls.call_args_list]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(done.audit["attempts"], 0)
        self.assertEqual(later.audit["counts"]["cached"], 9)
        self.assertTrue(all(x["cached"] == 4 for x in done.audit["term_coverage"]))
        self.assertEqual(later.results, done.results)
        self.assertEqual(later.audit["counts"]["urls"], 4)
