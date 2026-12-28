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
from wide_web_search.calendar_dates import calendar_day
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.details import phrase
from wide_web_search.engine import search
from wide_web_search.exchange import load, merge
from wide_web_search.leads import (
    alternatives,
    automatic_limit,
    collect,
    followup,
    lead_page,
    regional_token,
    tokens,
)
from wide_web_search.mcp import Session
from wide_web_search.mentions import mentions
from wide_web_search.model import term_key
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

    def test_cjk_punctuation_separates_prose_from_web_and_email_addresses(self):
        for open_mark, close_mark in [
            ("，", "。"), ("（", "）"), ("「", "」"), ("【", "】"), ("；", "，"),
        ]:
            text = f"海风观测站 HF-27{open_mark}https://example.org/AA-99/2026-01-01?q=99%{close_mark}读数6.5m/s"
            self.assertEqual(set(tokens(text)), {("identifier", "HF-27"), ("quantity", "6.5m/s")})
        self.assertEqual(
            list(tokens("本周记录，AB-88@sender.example，观测日期为2025年7月3日。")),
            [("date", "2025-07-03")],
        )

    def test_cjk_subject_touching_an_address_is_not_discarded_or_invented(self):
        cfg = settings("海风观测站")
        hits = [
            {"title": "海风观测站（https://example.org/AA-11）HF-27", "url": "https://example.org/a"},
            {"title": "资料，https://example.org/海风观测站，HF-99", "url": "https://example.org/b"},
        ]
        leads, _ = collect(cfg, hits)
        self.assertEqual([(x.token, x.count) for x in leads], [("HF-27", 1)])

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

    def test_code_dashes_identify_the_same_observation(self):
        for mark in ("-", "‐", "‑", "‒", "–", "−", "－"):
            shown = f"CE{mark}6"
            self.assertEqual(list(tokens("月球" + shown + "返回")), [("identifier", "CE-6")])
            self.assertTrue(phrase(shown).search("probe ce-6 arrived"))
            self.assertTrue(phrase("CE-6").search(term_key(shown)))
        for other in ("CE-60", "CE-6.2", "CE-6-2", "XCE-6", "X-CE-6", "CE-6B"):
            self.assertFalse(phrase("CE-6").search(term_key(other)))
        self.assertEqual(list(tokens("CE-6.2")), [])
        self.assertEqual(list(tokens("−1.5%")), [("quantity", "-1.5%")])

    def test_six_local_calendar_spellings_preserve_the_day(self):
        for lang in ("en", "zh", "ja", "fr", "de", "es"):
            for month in range(1, 13):
                value = f"2024-{month:02d}-17"
                displayed = regional_token("date", value, lang)
                self.assertEqual(calendar_day(displayed), calendar_day(value))
                self.assertTrue(phrase(value).search(term_key(displayed)))
            label = regional_token("quantity", "6.5m/s", lang)
            self.assertEqual(label, "6,5 m/s" if lang in ("de", "es", "fr") else "6.5 m/s")
            self.assertTrue(phrase("6.5m/s").search(term_key(label)))
        self.assertEqual(regional_token("quantity", "1.234kg", "de"), "1.234 kg")
        self.assertEqual(regional_token("quantity", "-12.5%", "fr"), '"-12,5 %"')

    def test_secondary_subject_must_be_supplied_by_the_user(self):
        cfg = settings("月球", aliases=["Moon"], sources=["hn", "wikipedia"])
        item = followup(cfg, "identifier", "CE-6")
        primary, other = alternatives(cfg, [item])
        self.assertEqual((primary.text, other.text), ('Moon "CE-6"', "月球 CE-6"))
        self.assertEqual((primary.lang, other.lang), ("en", "zh"))
        self.assertEqual(primary.origin, other.origin)
        cfg = replace(cfg, aliases=())
        primary, other = alternatives(cfg, [followup(cfg, "date", "2024-06-25")])
        self.assertEqual(other.text, "月球 2024年6月25日")
        self.assertEqual(primary.lang, other.lang)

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

    def test_variants_share_status_and_do_not_double_count_a_common_url(self):
        def fixture(spec, timeout):
            query = parse_qs(urlsplit(spec.url).query)["query"][0]
            if query == "Moon AB-22":
                self.calls.append(query)
                return feed(row("archive", "Moon AB‑22"), row("second", "Moon AB‑22"))
            return self.fetch(spec, timeout)

        cfg = replace(self.cfg, mode="exhaustive")
        doc = analyze(search(cfg, fetcher=fixture))
        self.assertEqual(len(self.calls), 7)
        self.assertIn("Moon June 25, 2024", self.calls)
        self.assertIn("Moon 1935.3 g", self.calls)
        item = lead_page(doc, kind="identifier", status="checked")["leads"][0]
        self.assertEqual(item["term"], "AB-22")
        self.assertEqual(item["queries"], ['Moon "AB-22"', "Moon AB-22"])
        self.assertEqual((item["planned_tasks"], item["completed_tasks"]), (2, 2))
        self.assertEqual((item["returned_urls"], item["new_matching_urls"]), (5, 2))
        self.assertEqual(item["urls"], 3)
        self.assertEqual(len(set(self.calls)), len(self.calls))

    def test_secondary_wording_stays_pending_if_the_budget_runs_out(self):
        cfg = replace(self.cfg, mode="exhaustive", budget=4)
        doc = analyze(search(cfg, fetcher=self.fetch))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(lead_page(doc, status="partial")["total"], 3)
        self.assertEqual(lead_page(doc, status="checked")["total"], 0)
        for item in lead_page(doc, status="partial")["leads"]:
            self.assertEqual((item["planned_tasks"], item["completed_tasks"]), (2, 1))
            self.assertTrue(any(j["reason"] == "budget" for j in doc.audit["jobs"]
                                if j.get("origin") == item["origin"]))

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
