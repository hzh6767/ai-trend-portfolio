"""Discovery from a public first pass. All providers and sites are offline fixtures."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tests.test_export import execute
from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.engine import search
from wide_web_search.exchange import load, merge
from wide_web_search.leads import automatic_limit, collect, lead_page, tokens
from wide_web_search.mcp import Session
from wide_web_search.mentions import mentions
from wide_web_search.planner import preview
from wide_web_search.render import export, markdown
from wide_web_search.storage import write_lines
from wide_web_search.summary import summary
from wide_web_search.transport import FetchError


def row(path, title, snippet=""):
    return {"url": "https://example.org/" + path, "title": title, "story_text": snippet}


def feed(*items):
    return json.dumps({"hits": list(items), "nbPages": 1}).encode()


class LeadTokens(unittest.TestCase):
    def test_reject_unsupported_and_non_content_values(self):
        for text in [
            "May 9 and 31/12/2021 or 2024 or 2024-02-30", "153779246 kg",
            "https://example.org/AB-2023/2025-09-10?q=50%", "www.example.org/BB-26",
            "AB-123@sender.example", "See example.org/2024-01-01",
            "plain text site:example.org", "A-2 abc-123 AB-12345678",
        ]:
            with self.subTest(text=text):
                self.assertEqual(list(tokens(text)), [])

    def test_conservative_locale_equivalence(self):
        expected = {
            ("identifier", "CE-6"), ("date", "2024-06-25"), ("quantity", "1935.3g"),
            ("quantity", "-12.5%"), ("quantity", "30km/h"),
        }
        for text in [
            "CE-6 2024年6月25日 1,935.3g −12.5% 30 km/h",
            "ＣＥ－６ 25 juin 2024 1.935,3 g -12,5 % 30km/h",
        ]:
            self.assertEqual(set(tokens(text)), expected)

    def test_topic_must_appear_in_the_same_observation(self):
        cfg = settings("Moon", aliases=["月球"], details=["AB-1"])
        base = {"url": "https://example.org/a", "source": "test"}
        hits = [
            {**base, "title": "Moon", "published": "2024-03-10", "publisher": "AB-2"},
            {**base, "title": "Other record", "snippet": "AB-3 19%"},
            {**base, "title": "Moon AB-4", "via": "https://example.org/links"},
            {**base, "title": "月球", "snippet": "AB-1 11.5%"},
            {**base, "title": "https://example.org/Moon", "snippet": "AB-5"},
        ]
        found, limits = collect(cfg, hits)
        self.assertEqual([x.token for x in found], ["11.5%"])
        self.assertEqual(found[0].proof, {"hit_id": 4, "field": "snippet"})
        self.assertFalse(any(limits.values()))

    def test_diversity_then_distinct_hosts_not_syndicated_copies(self):
        hits = [
            {"title": "Moon AA-1 2024-02-20 2024-03-20", "url": "https://example.org/a"},
            {"title": "Moon AA-1", "url": "https://example.org/a?utm_source=mirror"},
            {"title": "Moon BB-2", "url": "https://one.example.org/release"},
            {"title": "Moon BB-2", "url": "https://two.example.org/update"},
            {"title": "Moon 0.8kg", "url": "https://example.org/d"},
        ]
        entries, _ = collect(settings("Moon"), hits)
        self.assertEqual([x.kind for x in entries[:3]], ["identifier", "quantity", "date"])
        self.assertEqual(entries[0].token, "BB-2")
        copied = next(x for x in entries if x.token == "AA-1")
        self.assertEqual((copied.count, len(copied.links), len(copied.hosts)), (2, 1, 1))

    def test_caps_are_explicit(self):
        hit = {"title": "Moon AA-1 BB-2 CC-3 DD-4", "url": "https://example.org/"}
        with patch("wide_web_search.leads.MAX_PER_HIT", 3), patch("wide_web_search.leads.MAX_LEADS", 2):
            items, limits = collect(settings("Moon"), [hit])
        self.assertEqual(len(items), 2)
        self.assertEqual(limits, {"truncated_observations": 1, "omitted_occurrences": 1})


class Followup(unittest.TestCase):
    def setUp(self):
        intervals = patch.dict(SOURCES, {k: replace(v, interval=0) for k, v in SOURCES.items()})
        intervals.start()
        self.addCleanup(intervals.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = settings("Moon", sources=["hn"], budget=12, pages=1)
        self.calls = []

    def fetch(self, spec, _timeout):
        self.assertEqual(urlsplit(spec.url).hostname, "hn.algolia.com")
        query = parse_qs(urlsplit(spec.url).query)["query"][0]
        self.calls.append(query)
        if query == "Moon":
            return feed(row("log", "Moon AB-22", "June 25, 2024 · 1,935.3 g"))
        if query == 'Moon "AB-22"':
            return feed(
                row("log?utm_source=mirror", "Moon AB-22"), row("archive", "Moon AB-22 and ZZ-9"),
                row("indirect", "Unrelated AB-22"), row("nomatch", "Moon archive"),
            )
        return feed()

    def test_followup_returns_new_topical_observations_without_recursion(self):
        doc = analyze(search(self.cfg, fetcher=self.fetch))
        self.assertEqual(self.calls, ["Moon", 'Moon "AB-22"', 'Moon "1935.3g"', 'Moon "2024-06-25"'])
        self.assertEqual(doc.audit["attempts"], 4)
        data = {x["term"]: x for x in lead_page(doc)["leads"]}
        self.assertEqual(data["AB-22"]["status"], "checked")
        self.assertEqual(data["AB-22"]["returned_urls"], 4)
        self.assertEqual(data["AB-22"]["new_matching_urls"], 1)
        self.assertEqual(data["AB-22"]["urls"], 2)
        self.assertEqual(data["1935.3g"]["returned_urls"], 0)
        self.assertEqual(data["1935.3g"]["status"], "checked")
        self.assertEqual(data["ZZ-9"]["status"], "new")
        self.assertEqual(data["2024-06-25"]["status"], "checked")
        self.assertEqual(summary(doc)["leads"]["total"], 4)
        self.assertEqual(mentions(doc, "AB-22", also=["Moon"])["total"], 3)
        self.assertNotIn("items", summary(doc)["leads"])

    def test_opt_out_and_quick_are_offline_only(self):
        for cfg in (replace(self.cfg, expand=False), replace(self.cfg, mode="quick")):
            self.calls.clear()
            self.assertEqual(preview(cfg)["automatic_lead_limit"], 0)
            doc = analyze(search(cfg, fetcher=self.fetch))
            self.assertEqual(self.calls, ["Moon"])
            self.assertEqual(lead_page(doc, status="new")["total"], 3)
        self.assertEqual(automatic_limit(replace(self.cfg, sources=("wiki-links", "wikidata"))), 0)
        self.assertEqual(automatic_limit(replace(self.cfg, mode="exhaustive")), 6)

    def test_always_prioritize_explicit_missing_details(self):
        run = search(replace(self.cfg, details=("unseen",), budget=2), fetcher=self.fetch)
        self.assertEqual(self.calls, ["Moon", "Moon unseen"])
        self.assertEqual(lead_page(analyze(run), status="pending")["total"], 3)

    def test_budget_and_resume_keep_original_evidence(self):
        folder = self.root / "search"
        doc = analyze(search(replace(self.cfg, budget=1), folder=folder, fetcher=self.fetch))
        self.assertEqual(doc.audit["counts"]["leads_unfinished"], 3)
        self.assertEqual(lead_page(doc, status="pending")["total"], 3)
        self.calls.clear()
        doc = analyze(search(self.cfg, folder=folder, resume=True, fetcher=self.fetch))
        self.assertEqual(self.calls, ['Moon "AB-22"', 'Moon "1935.3g"', 'Moon "2024-06-25"'])
        self.assertEqual(doc.audit["attempts"], 3)
        self.assertEqual(doc.audit["counts"]["cached"], 1)
        self.assertEqual(lead_page(doc, status="checked")["total"], 3)
        self.calls.clear()
        doc = analyze(search(self.cfg, folder=folder, resume=True, fetcher=self.fetch))
        self.assertEqual(self.calls, [])
        self.assertEqual(lead_page(doc, status="checked")["total"], 3)

    def test_a_stopped_source_never_gets_a_further_lead(self):
        def stop(spec, timeout):
            if self.calls:
                self.calls.append("stop")
                raise FetchError("rate_limited", stop=True)
            return self.fetch(spec, timeout)

        doc = analyze(search(self.cfg, fetcher=stop))
        self.assertEqual(self.calls, ["Moon", "stop"])
        self.assertEqual(lead_page(doc, status="pending")["total"], 3)
        self.assertIn("source_stopped", doc.audit["jobs"][-1]["reason"])

    def test_offline_augmentation_and_rescan_keep_provenance(self):
        doc = analyze(search(self.cfg, fetcher=self.fetch))
        folder = self.root / "search"
        export(doc, folder)
        extra = self.root / "extra.jsonl"
        write_lines(extra, [{
            "title": "Moon", "url": "https://example.net/data", "quote": "12,5 kg reported",
            "locator": "Table 3", "publisher": "Manual",
        }])
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            updated = merge(folder, [extra])
            export(updated, self.root / "more")
            result = lead_page(load(self.root / "more"), kind="quantity", status="new")
        self.assertEqual(result["total"], 1)
        entry = result["leads"][0]
        self.assertEqual(entry["term"], "12.5kg")
        self.assertEqual(entry["example"]["locator"], "Table 3")
        self.assertEqual(entry["example"]["text"], "12,5 kg reported")

    def test_cli_and_mcp_match_with_pagination(self):
        doc = analyze(search(self.cfg, fetcher=self.fetch))
        folder = self.root / "result"
        export(doc, folder)
        session = Session()
        session.runs["sample"] = doc
        status, output, err = execute("leads", folder, "--kind", "identifier", "--top", 1, "--json")
        self.assertEqual((status, err), (0, ""))
        first = session.invoke("search_leads", {"run_id": "sample", "kind": "identifier", "limit": 1})
        self.assertEqual(first.pop("run_id"), "sample")
        self.assertEqual(first, json.loads(output))
        self.assertEqual(first["next_offset"], 1)
        second = lead_page(doc, kind="identifier", offset=1)
        self.assertEqual(second["leads"][0]["term"], "ZZ-9")
        self.assertIsNone(second["next_offset"])
        self.assertIn("Continue with --offset 1", execute("leads", folder, "--top", 1)[1])
        self.assertEqual(execute("leads", folder, "--top", 101)[0], 2)
        self.assertTrue(session.tools["search_leads"]["annotations"]["readOnlyHint"])
        self.assertFalse(session.tools["search_leads"]["annotations"]["openWorldHint"])

    def test_cli_discovery_demo_and_annotations_are_reproducible(self):
        folder = self.root / "walkthrough"
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            status, out, errors = execute("demo", "--discovery", "--json", "--out", folder)
        self.assertEqual((status, errors), (0, ""))
        data = json.loads(out)
        self.assertEqual(data["attempts"], 3)
        self.assertEqual(data["leads"]["total"], 4)
        self.assertTrue(data["demo"])
        doc = load(folder)
        self.assertIn("发现的线索", markdown(doc))
        leads = lead_page(doc, status="checked")["leads"]
        self.assertEqual([x["new_matching_urls"] for x in leads], [1, 1])
        self.assertEqual([x["term"] for x in leads], ["HF-27", "6.5m/s"])
        self.assertEqual(lead_page(doc, status="new")["total"], 1)
        self.assertEqual(lead_page(doc, status="pending")["total"], 1)
        for item in lead_page(doc)["leads"]:
            hit = doc.hits[item["example"]["hit_id"] - 1]
            self.assertEqual(hit["lead_evidence"][item["term"]], item["example"]["field"])
        self.assertNotIn("lead_evidence", doc.hits[3])
        self.assertNotIn("lead_evidence", doc.hits[4])

    def test_client_control_and_validation(self):
        session = Session(runner=lambda cfg: search(cfg, fetcher=self.fetch))
        args = {"topic": "Moon", "mode": "deep", "sources": ["hn"], "expand": False}
        summary = session.invoke("web_search", args)
        self.assertEqual(summary["leads"]["automatic_limit"], 0)
        self.assertEqual(self.calls, ["Moon"])
        for value in ("false", 0, 1, None):
            with self.assertRaises(ValueError):
                session.invoke("search_plan", {**args, "expand": value})
        for kwargs in [{"kind": "x"}, {"status": "x"}, {"offset": -1}, {"limit": True}]:
            with self.assertRaises(ValueError):
                lead_page(session.runs[summary["run_id"]], **kwargs)
