"""Incremental searches use verified reports only. Tests never contact providers."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.combine import combine
from wide_web_search.engine import search
from wide_web_search.exchange import load, merge
from wide_web_search.history import preview, update
from wide_web_search.integrity import seal, verify
from wide_web_search.render import export
from wide_web_search.storage import read_json, write_json, write_lines
from wide_web_search.transport import FetchError


def hn(title="Moon", *, url="https://example.org/moon", pages=1):
    hits = [{"title": title, "url": url}] if title else []
    return json.dumps({"hits": hits, "nbPages": pages}).encode()


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = settings("Moon", sources=["hn"], mode="quick", expand=False)
        self.offline = Mock(side_effect=AssertionError("unexpected request"))
        patcher = patch.dict(SOURCES, {k: replace(s, interval=0) for k, s in SOURCES.items()})
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, name, doc):
        folder = self.root / name
        export(doc, folder)
        self.assertTrue(verify(folder)["ok"])
        return folder

    def first(self, raw=None, *, name="first", cfg=None):
        raw = hn() if raw is None else raw
        run = search(cfg or self.cfg, fetcher=lambda *_: raw)
        return self.save(name, analyze(run))

    def test_no_change_is_a_true_no_op_including_empty_success(self):
        for number, title in enumerate(("Moon", "")):
            folder = self.first(hn(title), name=str(number))
            with patch("urllib.request.OpenerDirector.open", self.offline):
                before = load(folder)
                plan = preview(folder)
                doc = update(folder, fetcher=self.offline)
            self.assertFalse(self.offline.called)
            self.assertEqual((plan["attempts"], plan["pending"]), (0, 0))
            self.assertEqual((plan["reused"], plan["reused_empty"]), (1, number))
            self.assertEqual(doc.hits, before.hits)
            self.assertEqual(doc.audit["jobs"], before.audit["jobs"])
            self.assertEqual(doc.audit["history"]["batch"], "")
            self.assertTrue(verify(folder)["ok"])
            self.assertFalse((folder / ".checkpoint").exists())

    def test_chain_reuses_old_successes_and_attributes_only_fresh_observations(self):
        first = self.first(hn(pages=2))
        plan = preview([first], pages=3)
        self.assertTrue(plan["preview"])
        self.assertEqual(plan["pending_tasks"][0]["page"], 2)
        fetch = Mock(return_value=hn("New page", url="https://example.org/2", pages=2))
        second = update([first], pages=3, fetcher=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(parse_qs(urlsplit(fetch.call_args.args[0].url).query)["page"], ["1"])
        report = second.audit["history"]
        self.assertEqual((report["batch"], report["new_urls"], report["reused"]), ("R2", 1, 1))
        self.assertEqual((report["pending"], report["capped"]), (0, 0))
        self.assertEqual([h["rank"] for h in second.hits], [1, 11])
        self.assertEqual([h["original_hit"] for h in second.hits], [1, 1])
        self.assertTrue(second.hits[1]["task"].startswith("R2/"))
        previous = self.save("second", second)
        fetch = Mock(return_value=hn("Moon corrected"))
        third = update(previous, aliases=["Luna"], fetcher=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(parse_qs(urlsplit(fetch.call_args.args[0].url).query)["query"], ["Luna"])
        self.assertEqual([h["batch"] for h in third.hits], ["R1", "R2", "R3"])
        self.assertEqual(third.hits[-1]["contribution"], "new_evidence")
        self.assertEqual(third.audit["history"]["updated_urls"], 1)
        folder = self.save("third", third)
        again = update(folder, fetcher=self.offline)
        self.assertEqual(again.audit["history"]["reused"], 3)
        self.assertEqual(again.audit["history"]["terms"], ["Moon", "Luna"])
        self.assertEqual(again.hits, third.hits)
        self.assertEqual(again.audit["collection"], third.audit["collection"])
        self.assertEqual(again.audit["attempts"], 3)
        self.assertTrue(verify(first)["ok"] and verify(previous)["ok"])

    def test_existing_results_across_inputs_do_not_trigger_a_requery(self):
        one = self.first()
        two = self.first(hn("Luna"), cfg=replace(self.cfg, topic="Luna"), name="two")
        doc = update([one, two], aliases=["Luna"], fetcher=self.offline)
        self.assertEqual(doc.audit["history"]["previous_batches"], 2)
        self.assertEqual(doc.audit["history"]["reused"], 2)
        self.assertEqual(doc.audit["history"]["attempts"], 0)
        self.assertEqual([h["batch"] for h in doc.hits], ["R1", "R2"])
        self.assertEqual(doc.audit["collection"]["updated_urls"], 1)
        self.assertEqual(update(self.save("fused", doc), fetcher=self.offline).hits, doc.hits)

    def test_blocked_or_failed_queries_do_not_use_budget_twice(self):
        first = self.first()
        fetch = Mock(side_effect=FetchError("network_error"))
        failed = update(first, aliases=["A", "B"], budget=1, fetcher=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(failed.audit["history"]["pending"], 2)
        self.assertEqual(
            failed.audit["history"]["pending_reasons"], {"network_error": 1, "budget": 1}
        )
        fetch = Mock(return_value=hn("New evidence"))
        resumed = update(self.save("failed", failed), budget=2, fetcher=fetch)
        queries = [
            parse_qs(urlsplit(c.args[0].url).query)["query"][0] for c in fetch.call_args_list
        ]
        self.assertEqual(queries, ["A", "B"])
        self.assertEqual(resumed.audit["history"]["pending"], 0)
        self.assertEqual(resumed.audit["counts"]["errors"], 1)  # Earlier audit is retained.
        self.assertEqual(resumed.audit["attempts"], 4)

    def test_refresh_preserves_observations_and_invalidates_obsolete_page_chain(self):
        first = self.first(hn(pages=2), cfg=replace(self.cfg, pages=2))
        fetch = Mock(return_value=hn("Updated Moon", pages=2))
        doc = update(first, budget=1, refresh=True, fetcher=fetch)
        self.assertEqual(doc.audit["history"]["reused"], 0)
        self.assertEqual(doc.audit["history"]["updated_urls"], 1)
        self.assertEqual(len(doc.hits), 3)
        fetch = Mock(return_value=hn("Last page", url="https://example.org/new"))
        final = update(self.save("refresh", doc), fetcher=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(final.hits[-1]["page"], 2)
        self.assertEqual(final.audit["history"]["reused"], 1)
        self.assertEqual(final.audit["history"]["new_urls"], 1)

    def test_refresh_also_honours_rate_limits(self):
        fail = Mock(side_effect=FetchError("rate_limited", stop=True, delay=300))
        first = self.save("rate", analyze(search(self.cfg, fetcher=fail)))
        for refresh in (False, True):
            doc = update(first, aliases=["Luna"], refresh=refresh, fetcher=self.offline)
            report = doc.audit["history"]
            self.assertEqual(report["attempts"], 0)
            self.assertEqual(report["pending_reasons"], {"source_stopped/rate_limited": 2})

    def test_identical_refreshes_are_real_observations_not_new_evidence(self):
        first = self.first()
        second = update(first, refresh=True, fetcher=Mock(return_value=hn()))
        doc = update(self.save("second", second), refresh=True, fetcher=Mock(return_value=hn()))
        self.assertEqual([hit["contribution"] for hit in doc.hits], ["new_url", "repeat", "repeat"])
        self.assertEqual(doc.audit["history"]["new_urls"], 0)
        self.assertEqual(doc.audit["history"]["updated_urls"], 0)
        self.assertEqual(doc.audit["attempts"], 3)

    def test_offline_combine_keeps_the_active_scope_of_the_first_study(self):
        first = self.first()
        second = update(first, aliases=["Luna"], fetcher=Mock(return_value=hn("Luna")))
        other = self.first(hn("Sun"), name="other", cfg=replace(self.cfg, topic="Sun"))
        unrelated = update(other, aliases=["Solar"], fetcher=Mock(return_value=hn("Solar")))
        docs = [self.save("second", second), self.save("unrelated", unrelated)]
        final = update(self.save("combined", combine(docs)), fetcher=self.offline)
        self.assertEqual(final.audit["history"]["terms"], ["Moon", "Luna"])
        self.assertEqual(final.audit["history"]["reused"], 2)
        self.assertEqual(final.audit["history"]["previous_batches"], 4)
        self.assertEqual(len(final.hits), 4)

    def test_broad_success_cannot_replace_a_date_window(self):
        first = self.first(cfg=replace(self.cfg, since="2024-01-01", until="2024-01-05", budget=1))
        plan = preview(first)
        self.assertEqual(plan["pending_tasks"][0]["window"]["since"], "2024-01-01")
        fetch = Mock(return_value=hn("In window"))
        doc = update(first, fetcher=fetch)
        self.assertIn("numericFilters", parse_qs(urlsplit(fetch.call_args.args[0].url).query))
        self.assertEqual(doc.audit["history"]["reused"], 1)
        self.assertEqual(doc.audit["history"]["attempts"], 1)
        self.assertEqual(preview(self.save("window", doc))["reused"], 2)

    def test_source_allowlist_never_expands_to_another_input(self):
        one = self.first()
        two = self.first(b"[]", name="two", cfg=replace(self.cfg, sources=("wiby",)))
        report = preview([one, two], aliases=["Luna"])
        self.assertEqual(report["sources"], ["hn"])
        self.assertEqual([item["source"] for item in report["pending_tasks"]], ["hn"])
        doc = update([one, two], sources=["wiby"], fetcher=self.offline)
        self.assertEqual(doc.audit["history"]["reused_empty"], 1)
        third = self.save("third", doc)
        self.assertEqual(preview(third)["sources"], ["wiby"])
        fetch = Mock(return_value=b"[]")
        update(third, details=["new detail"], fetcher=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(urlsplit(fetch.call_args.args[0].url).hostname, "wiby.me")

    def test_wiki_uses_exact_cursor_when_a_short_page_was_saved(self):
        data = {"query": {"search": [{"title": "A"}]}, "continue": {"sroffset": 7}}
        first = self.first(json.dumps(data).encode(), cfg=replace(self.cfg, sources=("wikiquote",)))
        fetch = Mock(return_value=b'{"query":{"search":[{"title":"B"}]}}')
        doc = update(first, pages=2, fetcher=fetch)
        args = parse_qs(urlsplit(fetch.call_args.args[0].url).query)
        self.assertEqual(args["sroffset"], ["7"])
        self.assertEqual([h["rank"] for h in doc.hits], [1, 8])

    def test_arbitrary_page_length_affects_rank_not_the_size_of_the_delta(self):
        def page(n):
            return json.dumps(
                {"results": [{"url": f"https://example.org/{n}", "title": n}]}
            ).encode()

        with patch.dict("os.environ", WWS_SEARXNG_URL="https://search.example.org"):
            first = self.first(page("one"), cfg=replace(self.cfg, sources=("searxng",)))
            doc = update(first, pages=2, fetcher=Mock(return_value=page("two")))
        self.assertEqual([h["rank"] for h in doc.hits], [1, 2])
        self.assertEqual(doc.audit["history"]["new_hits"], 1)

    def test_external_evidence_survives_a_later_update(self):
        first = self.first()
        second = self.save("second", update(first, aliases=["A"], fetcher=Mock(return_value=hn())))
        file = self.root / "add.jsonl"
        write_lines(file, [{"title": "External", "url": "https://example.org/other"}])
        merged = self.save("merged", merge(second, [file]))
        doc = update(merged, aliases=["B"], fetcher=Mock(return_value=hn("Luna")))
        self.assertEqual(
            [b["kind"] for b in doc.audit["batches"]], ["search", "search", "merge", "search"]
        )
        self.assertEqual(doc.hits[2]["batch"], "R3")
        self.assertEqual(doc.hits[2]["source"], "external/native")
        self.assertEqual(doc.audit["history"]["reused"], 2)
        self.assertEqual(load(self.save("final", doc)).hits, doc.hits)

    def test_refuses_corruption_and_duplicates_before_any_network_request(self):
        first = self.first()
        with self.assertRaisesRegex(ValueError, "repeats"):
            update([first, first], aliases=["A"], fetcher=self.offline)
        audit = read_json(first / "audit.json")
        audit["jobs"][0]["key"] = "../invalid"
        write_json(first / "audit.json", audit)
        with self.assertRaisesRegex(ValueError, "changed report"):
            update(first, aliases=["A"], fetcher=self.offline)
        seal(first)
        with self.assertRaisesRegex(ValueError, "identity"):
            update(first, aliases=["A"], fetcher=self.offline)
        self.assertFalse(self.offline.called)
