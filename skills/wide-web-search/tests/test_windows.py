"""Calendar partitions, provider request shapes, pagination and resuming offline."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from wide_web_search import windows
from wide_web_search.analysis import analyze, assemble
from wide_web_search.catalog import SOURCES, settings, source_list
from wide_web_search.combine import combine_documents
from wide_web_search.endpoints import request_for
from wide_web_search.engine import search
from wide_web_search.exchange import load
from wide_web_search.mcp import Session
from wide_web_search.mentions import mentions
from wide_web_search.model import short_id, utc
from wide_web_search.planner import preview, seeds
from wide_web_search.render import export
from wide_web_search.storage import read_json, write_json
from wide_web_search.summary import page, summary
from wide_web_search.timeline import window_page


def config(**changes):
    base = dict(
        since="2024-02-29", until="2024-03-01", sources=list(windows.RULES),
        date_windows="range", expand=False, pages=1, retries=0,
    )
    return settings("Webb", **{**base, **changes})


def params(job):
    return parse_qs(urlsplit(request_for(job, ("en",)).url).query)


def get_params(**changes):
    cfg = config(**changes)
    return {j.source: params(j) for j in windows.jobs(cfg, seeds(cfg))}


class Intervals(unittest.TestCase):
    def test_clip_months_at_both_edges_and_include_the_leap_day(self):
        dates = windows.intervals("2023-12-30", "2024-03-01", "month", "quick", False)
        self.assertEqual(dates, [
            ("2023-12-30", "2023-12-31"), ("2024-01-01", "2024-01-31"),
            ("2024-02-01", "2024-02-29"), ("2024-03-01", "2024-03-01"),
        ])

    def test_week_ends_on_sunday_and_quarter_boundaries_follow_the_calendar(self):
        self.assertEqual(
            windows.intervals("2023-12-31", "2024-01-08", "week", "deep", True),
            [("2023-12-31", "2023-12-31"), ("2024-01-01", "2024-01-07"),
             ("2024-01-08", "2024-01-08")],
        )
        self.assertEqual(
            windows.intervals("2024-03-31", "2024-07-01", "quarter", "quick", False),
            [("2024-03-31", "2024-03-31"), ("2024-04-01", "2024-06-30"),
             ("2024-07-01", "2024-07-01")],
        )

    def test_inclusive_nonoverlapping_parts_even_at_datetime_limits(self):
        for start in [date.min, date(1900, 2, 15), date(2000, 2, 15), date.max - timedelta(days=35)]:
            end = start + timedelta(days=35)
            for interval in windows.INTERVALS:
                pairs = windows.intervals(start.isoformat(), end.isoformat(), interval, "deep", True)
                days = []
                for low, high in pairs:
                    a, b = date.fromisoformat(low), date.fromisoformat(high)
                    days.extend(a + timedelta(days=n) for n in range((b - a).days + 1))
                self.assertEqual(days, [start + timedelta(days=n) for n in range(36)])

    def test_require_bounded_partitions_and_never_hide_the_earliest_dates(self):
        with self.assertRaisesRegex(ValueError, "both since and until"):
            config(until="", date_windows="month")
        with self.assertRaisesRegex(ValueError, "36 date windows"):
            config(since="0001-01-01", until="9999-12-31", date_windows="year")
        for bad in ("fortnight", None, False, [], 1):
            with self.assertRaises(ValueError):
                config(date_windows=bad)
        self.assertEqual(
            windows.intervals("0001-01-01", "9999-12-31", "auto", "exhaustive", True),
            [("0001-01-01", "9999-12-31")],
        )

    def test_auto_uses_whole_range_then_a_complete_bounded_calendar_partition(self):
        since, until = "2024-01-01", "2024-12-31"
        for mode, expand in [("quick", True), ("deep", False), ("exhaustive", False)]:
            self.assertEqual(windows.intervals(since, until, "auto", mode, expand), [(since, until)])
        values = windows.intervals(since, until, "auto", "deep", True)
        self.assertEqual(values[0], (since, until))
        self.assertEqual(values[1:], windows.intervals(since, until, "quarter", "deep", True))
        self.assertFalse(windows.intervals("", "", "auto", "deep", True))
        self.assertFalse(windows.intervals(since, until, "off", "deep", True))

    def test_annual_catalogs_do_not_repeat_one_request_for_each_month(self):
        cfg = config(since="2023-11-15", until="2024-02-14", date_windows="month")
        plan = windows.schedule(cfg)
        self.assertEqual(len(plan["hn"]), 4)
        for name in ("datacite", "openlibrary"):
            self.assertEqual([(w.since, w.until) for w in plan[name]],
                             [("2023", "2023"), ("2024", "2024")])
            self.assertTrue(all(w.precision == "year" for w in plan[name]))


class SourceDates(unittest.TestCase):
    def test_date_filter_catalog_is_visible_in_sources_and_machine_plan(self):
        sources = {s["id"] for s in source_list() if s.get("date_filter")}
        self.assertEqual(sources, set(windows.RULES))
        cfg = config(sources=["openlibrary", "hn", "wikipedia", "github"])
        info = preview(cfg)["date_windows"]
        self.assertEqual(info["without_native_filter"], ["wikipedia", "github"])
        self.assertEqual(info["providers"]["openlibrary"][0]["date_kind"], "first_published")
        self.assertEqual(info["providers"]["hn"][0]["date_kind"], "submitted")
        self.assertNotIn("date_windows", preview(settings("Webb")))

    def test_field_names_inclusive_bounds_and_unchanged_pagination(self):
        args = get_params()
        self.assertEqual(args["crossref"]["query.bibliographic"], ["Webb"])
        self.assertEqual(args["crossref"]["filter"],
                         ["from-pub-date:2024-02-29,until-pub-date:2024-03-01"])
        self.assertEqual(args["openalex"]["filter"],
                         ["from_publication_date:2024-02-29,to_publication_date:2024-03-01"])
        self.assertEqual(args["datacite"]["query"], ["(Webb) AND publicationYear:[2024 TO 2024]"])
        self.assertEqual(args["openlibrary"]["q"], ["(Webb) AND first_publish_year:[2024 TO 2024]"])
        self.assertEqual(args["archive"]["q"], ["(Webb) AND date:[2024-02-29 TO 2024-03-01]"])
        self.assertEqual(args["archive"]["fl[]"], ["identifier", "title", "date", "creator"])
        self.assertEqual(args["arxiv"]["search_query"],
                         ['all:"Webb" AND submittedDate:[202402290000 TO 202403012359]'])
        self.assertEqual(args["hn"]["numericFilters"],
                         ["created_at_i>=1709164800,created_at_i<=1709337599"])
        self.assertEqual(args["stackoverflow"]["fromdate"], ["1709164800"])
        self.assertEqual(args["stackoverflow"]["todate"], ["1709337599"])
        cfg = config()
        job = windows.jobs(cfg, seeds(cfg))[0]
        later = replace(job, page=2)
        self.assertEqual(params(later)["offset"], ["10"])
        self.assertEqual(params(later)["filter"], params(job)["filter"])
        self.assertNotEqual(later.key, job.key)
        self.assertNotEqual(job.key, replace(job, window=None).key)

    def test_open_bounds_do_not_invent_dates_or_wrap_epoch_values(self):
        right = get_params(since="")
        self.assertEqual(right["crossref"]["filter"], ["until-pub-date:2024-03-01"])
        self.assertEqual(right["openlibrary"]["q"], ["(Webb) AND first_publish_year:[* TO 2024]"])
        self.assertNotIn("fromdate", right["stackoverflow"])
        self.assertNotIn("arxiv", right)
        left = get_params(until="")
        self.assertEqual(left["openalex"]["filter"], ["from_publication_date:2024-02-29"])
        self.assertEqual(left["hn"]["numericFilters"], ["created_at_i>=1709164800"])
        self.assertNotIn("todate", left["stackoverflow"])
        self.assertNotIn("arxiv", left)
        early = get_params(since="1899-01-01", until="1900-01-01")
        self.assertNotIn("hn", early)
        self.assertNotIn("stackoverflow", early)
        self.assertEqual(get_params(since="1800-01-01")["stackoverflow"]["fromdate"], ["0"])

    def test_plain_searches_remain_and_native_queries_use_only_selected_sources_and_names(self):
        cfg = config(aliases=["太空望远镜"], sources=["hn", "crossref", "github"],
                     date_windows="day", pages=2)
        tasks = preview(cfg)["tasks"]
        self.assertEqual(len(tasks), len({j["key"] for j in tasks}))
        plain = [j for j in tasks if j["angle"] in ("base", "alias")]
        self.assertEqual(len(plain), 3 * 2 * 2)
        self.assertFalse(any("window" in j for j in plain))
        dated = [j for j in tasks if j.get("window")]
        self.assertEqual(len(dated), 2 * 2 * 2 * 2)
        self.assertEqual({j["source"] for j in dated}, {"hn", "crossref"})
        self.assertEqual({j["text"] for j in dated}, {"Webb", "太空望远镜"})

    def test_short_budget_samples_the_entire_calendar_before_repeating_a_day(self):
        cfg = config(
            since="2024-01-01", until="2024-02-05", date_windows="day",
            sources=["crossref"], aliases=[f"name {i}" for i in range(12)],
        )
        planned = windows.jobs(cfg, seeds(cfg))
        self.assertEqual({j.window.since for j in planned[:2]}, {cfg.since, cfg.until})
        self.assertEqual(len({j.window for j in planned[:36]}), 36)
        self.assertEqual(len({j.question.text for j in planned[:13]}), 13)
        self.assertEqual(len({j.key for j in planned}), 36 * 13)

    def test_providers_divide_the_first_slices_and_then_cover_all_name_pairs(self):
        for count in (1, 2, 3, 4, 5, 11, 12, 13, 35, 36):
            cfg = config(
                since="2024-01-01", until=(date(2024, 1, 1) + timedelta(days=count-1)).isoformat(),
                sources=["hn", "crossref", "archive", "arxiv"], date_windows="day",
                aliases=["A", "B", "C", "D"],
            )
            with self.subTest(count=count):
                tasks = windows.jobs(cfg, seeds(cfg))
                self.assertEqual(len({j.window.since for j in tasks[:count]}), count)
                expected = {
                    (s, window, q.text) for s, spans in windows.schedule(cfg).items()
                    for window in spans for q in seeds(cfg)
                }
                self.assertEqual({(j.source, j.window, j.question.text) for j in tasks}, expected)
                self.assertEqual(len(tasks), len(expected))

    def test_auto_prioritizes_the_unsplit_range_on_every_provider(self):
        cfg = config(
            since="2024-01-01", until="2024-12-31", date_windows="auto",
            mode="deep", expand=True, aliases=["A", "B"],
        )
        tasks = windows.jobs(cfg, seeds(cfg))
        first = tasks[:len(cfg.sources)]
        self.assertEqual([j.source for j in first], list(cfg.sources))
        for job in first:
            self.assertEqual(job.window, windows.schedule(cfg)[job.source][0])
        self.assertEqual(len({j.key for j in tasks}), len(tasks))

    def test_off_keeps_the_older_plan_and_auto_reuses_existing_run_identity(self):
        cfg = config(date_windows="auto")
        original = asdict(cfg)
        for k in ("budget", "timeout", "deadline", "retries", "workers", "pages",
                  "details", "date_windows"):
            del original[k]
        self.assertEqual(cfg.identity(), short_id([1, original], 32))
        disabled = replace(cfg, date_windows="off")
        self.assertNotEqual(cfg.identity(), disabled.identity())
        self.assertFalse(any(j.get("window") for j in preview(disabled)["tasks"]))

    def test_mcp_plan_returns_fields_and_accepts_bounded_slices_offline(self):
        plan = Session().invoke("search_plan", {
            "topic": "Webb", "since": "2024-01-01", "until": "2024-03-31",
            "date_windows": "month", "sources": ["crossref"],
        })
        self.assertEqual(len(plan["date_windows"]["providers"]["crossref"]), 3)
        self.assertNotIn("tasks", plan)


def sample(job, *_):
    flag = job.window
    day = flag.since if flag else "2025-07-04"
    title = f"Webb {day} data" if flag else "Webb broad search"
    return {
        "status": "ok", "reason": "", "fetched_at": utc(), "more": False,
        "items": [{
            "title": title, "url": "https://example.org/a", "published": day,
            "date_kind": "published", "snippet": "7.2 m/s" if flag else "6.5 m/s",
        }],
    }


class Results(unittest.TestCase):
    def setUp(self):
        self.cfg = config(sources=["crossref"], date_windows="day", workers=1)
        for name in windows.RULES:
            fake_clock = patch.dict(SOURCES, {name: replace(SOURCES[name], interval=0)})
            fake_clock.start()
            self.addCleanup(fake_clock.stop)
        request = patch("wide_web_search.engine._attempt", side_effect=sample)
        self.calls = request.start()
        self.addCleanup(request.stop)

    def test_unfiltered_broad_lookups_and_daily_slices_have_independent_checkpoints(self):
        cfg = replace(self.cfg, budget=2)
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "search"
            first = analyze(search(cfg, folder=p))
            self.assertEqual(first.audit["date_search"]["status"], {"results": 1, "unchecked": 1})
            self.assertEqual(first.audit["term_coverage"][0]["completed"], 1)
            self.assertEqual(first.audit["term_coverage"][0]["planned"], 1)
            export(first, p)
            finished = analyze(search(cfg, folder=p, resume=True))
            self.assertEqual(finished.audit["attempts"], 1)
            self.assertEqual(finished.audit["date_search"]["status"], {"results": 2})
            self.assertEqual(finished.audit["date_search"]["windows"][0]["cached"], 1)
            self.assertEqual(finished.audit["counts"]["unresolved"], 0)
            export(finished, p)
            rebuilt = load(p)
            self.assertEqual(rebuilt.hits, finished.hits)
            self.assertEqual(rebuilt.audit["date_search"], finished.audit["date_search"])
            self.assertEqual(search(cfg, folder=p, resume=True).attempts, 0)
            with self.assertRaisesRegex(ValueError, "incompatible"):
                search(replace(cfg, date_windows="range"), folder=p, resume=True)
        keys = [call.args[0].key for call in self.calls.call_args_list]
        self.assertEqual(len(keys), 3)
        self.assertEqual(len(set(keys)), 3)

    def test_resume_rejects_a_mislabeled_date_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            run = search(self.cfg, folder=path)
            a, b = [r for r in run.rows if r.get("window")]
            file = path / ".checkpoint" / (a["key"] + ".json")
            record = read_json(file)
            record["window"] = b["window"]
            write_json(file, record)
            with self.assertRaisesRegex(ValueError, "invalid checkpoint"):
                search(self.cfg, folder=path, resume=True)
            self.assertEqual(self.calls.call_count, 3)

    def test_import_rejects_a_date_task_relabelled_with_another_valid_interval(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            doc = analyze(search(self.cfg))
            a, b = [r for r in doc.audit["jobs"] if r.get("window")]
            a["window"] = dict(b["window"])
            export(doc, folder)
            with self.assertRaisesRegex(ValueError, "invalid saved date search"):
                load(folder, require_manifest=True)

    def test_rebuild_discards_stale_derived_window_flags_even_on_a_broad_hit(self):
        doc = analyze(search(self.cfg))
        plain, first, second = doc.hits
        plain.update(window=first["window"], window_id="D1", window_only=True,
                     window_match="inside", original_time_match="inside")
        first["window_id"] = second["window_id"]
        rebuilt = assemble(self.cfg, doc.audit, doc.hits)
        self.assertEqual(page(rebuilt, window_only=True)["total"], 0)
        self.assertEqual(page(rebuilt, publication="inside", match="6.5")["total"], 0)
        self.assertEqual(mentions(rebuilt, "7.2 m/s", window="D1")["total"], 1)
        self.assertEqual(mentions(rebuilt, "7.2 m/s", window="D2")["total"], 1)
        self.assertNotIn("window", plain)

    def test_reloaded_mixed_search_uses_original_boundaries_for_every_hit(self):
        one = analyze(search(self.cfg))
        two = analyze(search(replace(self.cfg, since="2025-07-04", until="2025-07-04")))
        doc = combine_documents([(one, None), (two, None)])
        for hit in doc.hits:
            hit["original_time_match"] = "outside"
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            export(doc, out)
            rebuilt = load(out)
        result = page(rebuilt, publication="inside", batch="R2", match="6.5")
        self.assertEqual(result["total"], 1)
        matched = result["results"][0]["matching_hit"]
        self.assertEqual(matched["original_time_match"], "inside")
        self.assertEqual(matched["published"], "2025-07-04")
        self.assertEqual(matched["date_kind"], "published")
        self.assertEqual(page(rebuilt, publication="inside", batch="R1", match="6.5")["total"], 0)

    def test_legacy_arxiv_atom_date_is_a_submission_and_cannot_prove_publication(self):
        doc = analyze(search(replace(self.cfg, sources=("arxiv",))))
        self.assertTrue(all(hit["date_kind"] == "submitted" for hit in doc.hits))
        self.assertEqual(page(doc, publication="inside")["total"], 0)
        self.assertEqual(page(doc, publication="outside")["total"], 0)
        self.assertEqual(doc.audit["date_search"]["returned_dates"], {"inside": 2})

    def test_chronological_audit_with_out_of_order_requests_and_resume(self):
        cfg = replace(self.cfg, until="2024-03-12", budget=3)
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            first = analyze(search(cfg, folder=out))
            report = first.audit["date_search"]["windows"]
            dates = [w["since"] for w in report]
            self.assertEqual(dates, sorted(dates))
            self.assertEqual([w["id"] for w in report if w["completed"]], ["D1", "D13"])
            self.assertEqual(first.audit["date_search"]["status"]["unchecked"], 11)
            again = analyze(search(replace(cfg, budget=16), folder=out, resume=True))
            second = again.audit["date_search"]["windows"]
            self.assertEqual([w["since"] for w in second], dates)
            self.assertEqual([w["id"] for w in second if w["cached"]], ["D1", "D13"])
            self.assertEqual(again.audit["attempts"], 11)
            self.assertEqual(again.audit["date_search"]["status"], {"results": 13})

    def test_full_second_page_for_one_date_cannot_close_another_window(self):
        def limited(job, *_):
            if job.window and job.window.since == self.cfg.since and job.page == 2:
                return dict(status="error", reason="timeout", fetched_at=utc(), items=[])
            return {**sample(job), "more": job.page == 1}

        self.calls.side_effect = limited
        doc = analyze(search(replace(self.cfg, pages=2)))
        unfinished = doc.audit["unresolved_jobs"]
        self.assertEqual(len(unfinished), 1)
        self.assertEqual(len(doc.audit["capped_jobs"]), 1)
        one, two = doc.audit["date_search"]["windows"]
        self.assertEqual((one["status"], one["capped"], one["unresolved"]), ("partial", 1, 1))
        self.assertEqual((two["status"], two["capped"], two["unresolved"]), ("results", 0, 0))
        pending = {job["key"] for job in doc.audit["jobs"] if job.get("window_id") == one["id"]}
        self.assertIn(unfinished[0], pending)
        self.assertIn(doc.audit["capped_jobs"][0], pending)

    def test_capped_and_exhausted_are_distinct_from_an_empty_or_unchecked_probe(self):
        def empty(job, *_):
            if job.window and job.window.since == self.cfg.since:
                return dict(status="empty", reason="", more=False, fetched_at=utc(), items=[])
            return {**sample(job), "more": True}

        self.calls.side_effect = empty
        doc = analyze(search(replace(self.cfg, pages=3)))
        one, two = window_page(doc.audit)["windows"]
        self.assertEqual([one[k] for k in ("status", "planned", "completed", "empty", "exhausted")],
                         ["empty", 3, 1, 1, 2])
        self.assertEqual([two[k] for k in ("status", "completed", "capped", "unresolved")],
                         ["partial", 3, 1, 0])

    def test_a_search_window_does_not_certify_a_returned_publication_date(self):
        def inconsistent(job, *_):
            data = sample(job)
            if job.window:
                data["items"][0]["published"] = "2023" if job.window.since == self.cfg.since else "2024"
            return data

        self.calls.side_effect = inconsistent
        doc = analyze(search(self.cfg))
        data = doc.audit["date_search"]
        self.assertEqual(data["returned_dates"], {"uncertain": 1, "outside": 1})
        self.assertIn("window_mismatch", [g["code"] for g in doc.audit["gaps"]])
        self.assertEqual(len(doc.hits), 3)
        self.assertEqual(page(doc, publication="inside")["total"], 0)
        self.assertEqual(page(doc, window="D1", publication="uncertain")["total"], 0)
        self.assertEqual(page(doc, window="D2", publication="uncertain")["total"], 1)

    def test_annual_and_community_fields_keep_their_own_precision_and_meaning(self):
        def annotate(job, *_):
            data = sample(job)
            data["items"][0].update(
                date_kind=windows.RULES[job.source].date_kind, url="https://example.org/" + job.source,
            )
            return data

        self.calls.side_effect = annotate
        doc = analyze(search(replace(self.cfg, sources=("datacite", "hn"))))
        native = [h for h in doc.hits if "window_id" in h]
        self.assertEqual([h["window_match"] for h in native], ["inside"] * 3)
        self.assertEqual([h["time_match"] for h in native], ["uncertain", "unknown", "unknown"])
        self.assertEqual(page(doc, publication="inside")["total"], 0)
        self.assertEqual(doc.audit["date_search"]["additional_urls"], 0)

    def test_bounded_pages_include_requested_lookup_and_do_not_cross_observations(self):
        doc = analyze(search(self.cfg))
        first = window_page(doc.audit, 0, 1)
        self.assertEqual(first["next_offset"], 1)
        self.assertIsNone(window_page(doc.audit, first["next_offset"], 1)["next_offset"])
        self.assertEqual(first["windows"][0]["id"], "D1")
        for start, size in [(-1, 1), (0, 0), (0, 101)]:
            with self.assertRaises(ValueError):
                window_page(doc.audit, start, size)
        self.assertNotIn("windows", summary(doc)["date_search"])
        self.assertEqual(doc.results[0]["time_match"], "conflict")
        self.assertEqual(page(doc, window="D1", match="6.5")["total"], 0)
        self.assertEqual(page(doc, publication="outside", match="7.2")["total"], 0)
        item = page(doc, publication="inside", window="D1")["results"][0]
        self.assertEqual(item["matching_observations"], 1)
        self.assertEqual(item["matching_hit"]["window_id"], "D1")
        self.assertEqual(item["matching_hit"]["published"], "2024-02-29")
        self.assertEqual(mentions(doc, "6.5 m/s", window="D2")["total"], 0)
        record = mentions(doc, "7.2 m/s", window="D2")["observations"][0]
        self.assertEqual(record["window_match"], "inside")
        self.assertEqual(record["window_id"], "D2")
        with self.assertRaisesRegex(ValueError, "unknown date window"):
            page(doc, window="D3")
        with self.assertRaisesRegex(ValueError, "publication date status"):
            mentions(doc, "Webb", publication="conflict")

    def test_window_comparison_tracks_changed_evidence_and_original_ids(self):
        doc = analyze(search(self.cfg))
        report = doc.audit["date_search"]
        self.assertEqual(report["changes"], {"new_evidence": 2})
        self.assertEqual(report["updated_urls"], 1)
        self.assertEqual(report["additional_urls"], 0)
        self.assertEqual(report["baseline_urls"], 1)
        shown = page(doc, window="D2", window_change="new_evidence")["results"][0]
        peer = shown["matching_hit"]["comparison_hit_id"]
        self.assertEqual(doc.hits[peer - 1]["snippet"], "6.5 m/s")
        self.assertEqual(shown["matching_hit"]["snippet"], "7.2 m/s")
        self.assertEqual(shown["matching_hit"]["different_fields"], ["title", "snippet", "published"])
        self.assertEqual(mentions(doc, "6.5m/s", window_change="new_evidence")["total"], 0)
        self.assertEqual(mentions(doc, "7.2m/s", window_change="new_evidence")["total"], 2)
        with self.assertRaisesRegex(ValueError, "change type"):
            page(doc, window_change="unknown")
        with self.assertRaisesRegex(ValueError, "window_only"):
            page(doc, window_only=True, window_change="repeat")

    def test_same_text_retrieved_at_a_new_position_is_a_repeat(self):
        def same(job, *_):
            base = sample(replace(job, window=None))
            if job.window and job.window.since == self.cfg.since:
                base["items"][0]["snippet"] = "new text"
            return base

        self.calls.side_effect = same
        doc = analyze(search(self.cfg))
        self.assertEqual(doc.audit["date_search"]["changes"], {"new_evidence": 1, "repeat": 1})
        self.assertEqual(page(doc, window_change="repeat")["total"], 1)
        self.assertEqual(page(doc, window_change="repeat", window="D1")["total"], 0)
        self.assertEqual(page(doc, window_change="new_evidence", window="D2")["total"], 0)
        self.assertNotIn("comparison_hit_id", doc.hits[-1])
        session = Session()
        rid = session.remember(doc, 1)["run_id"]
        query = {"run_id": rid, "window_change": "new_evidence"}
        item = session.invoke("search_page", query)["results"][0]
        self.assertEqual(item["matching_hit"]["different_fields"], ["snippet"])
        records = session.invoke("search_evidence", {**query, "result_id": item["id"]})
        self.assertEqual(records["total"], 1)
        self.assertEqual(records["observations"][0]["window_id"], "D1")
        record = session.invoke("search_mentions", {**query, "term": "new text"})
        self.assertEqual(record["observations"][0]["comparison_hit_id"], 1)

    def test_combined_date_comparison_uses_all_ordinary_searches_and_reindexes_peers(self):
        def updates(job, *_):
            row = sample(job)
            if job.window or job.source == "openalex":
                row["items"][0]["url"] = "https://example.org/second"
            return row

        self.calls.side_effect = updates
        filtered = analyze(search(self.cfg))
        self.assertEqual(filtered.audit["date_search"]["additional_urls"], 1)
        earlier = analyze(search(replace(self.cfg, sources=("openalex",), date_windows="off")))
        both = combine_documents([(earlier, None), (filtered, None)])
        found = page(both, window_change="new_evidence", change="new_evidence", batch="R2")
        self.assertEqual(found["total"], 1)
        self.assertEqual(both.audit["date_search"]["additional_urls"], 0)
        self.assertEqual(both.audit["date_search"]["updated_urls"], 1)
        self.assertEqual(found["results"][0]["matching_hit"]["comparison_hit_id"], 1)
        self.assertEqual(page(both, window_only=True)["total"], 0)
        self.assertEqual(page(filtered, window_only=True)["total"], 1)
        reverse = combine_documents([(filtered, None), (earlier, None)])
        different = page(reverse, window_change="new_evidence", change="new_url", batch="R1")
        self.assertEqual(different["total"], 1)
        peer = different["results"][0]["matching_hit"]["comparison_hit_id"]
        self.assertEqual(reverse.hits[peer-1]["batch"], "R2")

    def test_window_only_excludes_broad_results_but_keeps_urls_read_after_search(self):
        def distinct(job, *_):
            row = sample(job)
            if job.window:
                row["items"][0]["url"] = "https://example.org/new"
            return row

        self.calls.side_effect = distinct
        doc = analyze(search(self.cfg))
        result = page(doc, window_only=True)
        self.assertEqual(doc.audit["date_search"]["additional_urls"], 1)
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["results"][0]["matching_observations"], 2)
        self.assertEqual(mentions(doc, "Webb", window_only=True)["total"], 2)
        self.assertEqual(mentions(doc, "6.5 m/s", window_only=True)["total"], 0)
        session = Session()
        rid = session.remember(doc, 1)["run_id"]
        found = session.invoke("search_page", {"run_id": rid, "window_only": True})
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["results"][0]["matching_hit"]["url"], "https://example.org/new")
        follow = {**doc.hits[0], "url": "https://example.org/new", "source": "page",
                  "category": "page", "task": "read/1", "quote": "Webb", "kind": "page_excerpt"}
        after = assemble(self.cfg, doc.audit, [*doc.hits, follow])
        self.assertEqual(after.audit["date_search"]["additional_urls"], 1)
        self.assertEqual(page(after, window_only=True)["results"][0]["matching_observations"], 2)
        self.assertEqual(page(after, window_only=True, match="broad")["total"], 0)

    def test_no_native_queries_or_date_filters_on_an_undated_run(self):
        doc = analyze(search(replace(self.cfg, since="", until="", date_windows="auto")))
        self.assertNotIn("date_search", summary(doc))
        self.assertEqual(window_page(doc.audit)["total"], 0)
        self.assertNotIn("window", doc.hits[0])
        with self.assertRaisesRegex(ValueError, "with dates"):
            page(doc, publication="unknown")

    def test_combined_searches_renumber_date_windows_and_keep_original_date_decisions(self):
        one = analyze(search(self.cfg))
        two = analyze(search(replace(self.cfg, since="2025-07-04", until="2025-07-04")))
        doc = combine_documents([(one, None), (two, None)])
        self.assertTrue(doc.audit["mixed_dates"])
        self.assertEqual([(w["batch"], w["id"]) for w in doc.audit["date_search"]["windows"]],
                         [("R1", "D1"), ("R1", "D2"), ("R2", "D3")])
        self.assertEqual(page(doc, batch="R1", window="D3")["total"], 0)
        self.assertEqual(page(doc, batch="R2", window="D3", publication="inside")["total"], 1)
        self.assertEqual(mentions(doc, "6.5 m/s", publication="inside", batch="R1")["total"], 0)
        self.assertEqual(mentions(doc, "6.5 m/s", publication="inside", batch="R2")["total"], 1)
        self.assertEqual([h["window_id"] for h in one.hits if h.get("window")], ["D1", "D2"])
        self.assertTrue(all(h["time_match"] == "any" for h in doc.hits))

    def test_mcp_window_audit_pages_and_calls_filter_the_identical_observation(self):
        doc = analyze(search(self.cfg))
        session = Session()
        run_id = session.remember(doc, 1)["run_id"]
        audit = session.invoke("search_audit", {"run_id": run_id, "section": "windows"})
        self.assertEqual(audit["windows"][0]["id"], "D1")
        query = {"run_id": run_id, "window": "D1", "publication": "inside"}
        found = session.invoke("search_page", query)
        self.assertEqual(found["total"], 1)
        result = found["results"][0]
        record = session.invoke("search_evidence", {**query, "result_id": result["id"]})
        self.assertEqual(record["total"], 1)
        self.assertEqual(record["observations"][0]["id"], result["matching_hit"]["hit_id"])
        self.assertEqual(session.invoke("search_mentions", {**query, "term": "6.5 m/s"})["total"], 0)
        self.assertEqual(session.invoke("search_mentions", {**query, "term": "Webb"})["total"], 1)
