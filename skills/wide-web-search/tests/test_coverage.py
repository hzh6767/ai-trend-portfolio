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


    def test_three_leads_fit_without_sacrificing_distinct_names_or_providers(self):
        cfg = replace(self.cfg, expand=True, mode="deep", budget=9)
        self.assertEqual(opening_size(cfg), 6)

        def fixture(job, *_):
            data = reply(job)
            data["items"][0]["title"] = "Alpha AX-27 12.5kg 2024-06-25"
            return data

        self.calls.side_effect = fixture
        run = search(cfg)
        completed = [r for r in run.rows if r["status"] == "ok"]
        base = [r for r in completed if r["angle"] in ("base", "alias")]
        leads = [r for r in completed if r["angle"] == "lead"]
        self.assertEqual(len(base), 6)
        self.assertEqual({r["text"] for r in base}, {"Alpha", *cfg.aliases})
        self.assertEqual({r["source"] for r in base}, set(cfg.sources))
        self.assertEqual({r["text"] for r in leads}, {
            'Alpha "AX-27"', 'Alpha "12.5kg"', 'Alpha "2024-06-25"',
        })
        self.assertEqual(sum(r["attempts"] for r in run.rows), run.attempts)
        self.assertEqual(self.calls.call_count, 9)

    def test_unused_followup_slots_return_to_the_base_plan(self):
        cfg = replace(self.cfg, expand=True, mode="deep", budget=9)
        run = search(cfg)
        completed = [r for r in run.rows if r["status"] == "ok"]
        self.assertEqual(len(completed), 9)
        self.assertTrue(all(r["angle"] in ("base", "alias") for r in completed))
        self.assertEqual(len({r["key"] for r in completed}), 9)

    def test_reserved_slots_put_user_priorities_before_automatic_leads(self):
        cfg = replace(
            self.cfg, expand=True, mode="deep", budget=9,
            details=("unseen",), sites=("example.org",), since="2024-06-01",
        )

        def fixture(job, *_):
            data = reply(job)
            data["items"][0]["title"] = "Alpha AX-27 12.5kg 2024-06-25"
            return data

        self.calls.side_effect = fixture
        run = search(cfg)
        checked = [r["angle"] for r in run.rows if r["status"] == "ok"]
        self.assertEqual([checked.count(k) for k in ("detail", "site", "time", "lead")], [1, 1, 1, 0])

    def test_late_reordering_and_resume_never_lose_a_completed_lookup(self):
        cfg = replace(self.cfg, expand=True, mode="deep", budget=9, workers=1)

        def fixture(job, *_):
            data = reply(job)
            if job.question.angle in ("base", "alias"):
                if self.calls.call_count <= 6:
                    data["items"][0]["title"] = "Alpha AX-27"
                else:
                    data["items"][0].update(
                        title="Alpha AA-1 AA-2 AA-3",
                        url="https://host" + str(self.calls.call_count) + ".example.org/report",
                    )
            return data

        self.calls.side_effect = fixture
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "example"
            first = search(cfg, folder=folder)
            original = [r for r in first.rows if r["angle"] == "lead" and r["status"] == "ok"]
            self.assertEqual(len(original), 1)
            self.assertEqual(original[0]["text"], 'Alpha "AX-27"')
            later = search(replace(cfg, budget=150), folder=folder, resume=True)
        previous = next(row for row in later.rows if row["key"] == original[0]["key"])
        self.assertTrue(previous["cached"])
        self.assertEqual(previous["items"], original[0]["items"])
        calls = [c.args[0].key for c in self.calls.call_args_list]
        self.assertEqual(len(calls), len(set(calls)))
        self.assertEqual(set(calls), {r["key"] for r in later.rows if r["status"] == "ok"})
