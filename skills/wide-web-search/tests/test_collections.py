"""Every input observation remains individually inspectable after offline combination."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from tests.test_export import execute
from wide_web_search.analysis import analyze
from wide_web_search.catalog import settings
from wide_web_search.combine import combine, combine_documents
from wide_web_search.demo import demo, discovery_demo
from wide_web_search.engine import Run
from wide_web_search.exchange import load, merge
from wide_web_search.integrity import verify
from wide_web_search.mentions import mentions
from wide_web_search.model import Item, Task
from wide_web_search.planner import seeds
from wide_web_search.reader import read_pages
from wide_web_search.render import export
from wide_web_search.storage import read_json, write_json, write_lines

SITE = "https://example.org/"
NOW = "2026-01-02T01:00:00+00:00"
PRIMARY = [
    Item(SITE + "shared?utm_source=one", "Station report", "First reading HF-27 at 6.5 m/s."),
    Item(SITE + "same", "Station schedule", "Open in July."),
    Item(SITE + "one", "Station appendix", "Early data only."),
]
SECONDARY = [
    Item(SITE + "two", "Station instruments", "Late data only."),
    Item(SITE + "shared", "Station report", "Corrected reading HF-27 at 7.2 m/s."),
    Item(SITE + "same", "Station schedule", "Open in July."),
]


def sample(items, name="Station", *, more=False, page=1, source="hn", **options):
    cfg = settings(name, sources=[source], mode="quick", **options)
    terms = seeds(cfg)
    job = Task(source, terms[0], page, 10)
    row = {
        **job.dump(), "fetched_at": NOW, "status": "ok" if items else "empty",
        "reason": "", "more": more, "attempts": 1,
        "items": [asdict(item) for item in items],
    }
    return analyze(Run(cfg, terms, [], [row], NOW, NOW, 1))


def joined(*docs):
    return combine_documents((doc, None) for doc in docs)


class Collections(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.root / "first input"
        self.b = self.root / "第二次"
        self.out = self.root / "combined"
        self.first = sample(PRIMARY, details=["First reading"])
        self.second = sample(SECONDARY, details=["Corrected reading"])
        export(self.first, self.a)
        export(self.second, self.b)

    def test_offline_cli_reconciles_all_rows_and_verifies_new_files(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            code, raw, _ = execute("combine", self.a, self.b, "--out", self.out, "--json")
        self.assertEqual(code, 0, raw)
        info = json.loads(raw)
        self.assertEqual(info["counts"]["hits"], 6)
        self.assertEqual(info["counts"]["urls"], 4)
        c = info["collection"]
        self.assertEqual((c["variants"], c["shared_urls"], c["updated_urls"]), (5, 2, 1))
        self.assertEqual([r["new_urls"] for r in c["runs"]], [3, 1])
        self.assertEqual([r["exclusive_urls"] for r in c["runs"]], [1, 1])
        self.assertEqual([r["new_variants"] for r in c["runs"]], [3, 2])
        self.assertEqual([r["new_hosts"] for r in c["runs"]], [1, 0])
        for folder in (self.a, self.b, self.out):
            self.assertTrue(verify(folder)["ok"])
        doc = load(self.out)
        self.assertEqual(doc.audit["collection"], c)
        self.assertEqual([h["contribution"] for h in doc.hits[3:]], ["new_url", "new_evidence", "repeat"])
        self.assertEqual([h["original_hit"] for h in doc.hits], [1, 2, 3, 1, 2, 3])
        self.assertEqual({d["text"] for d in doc.audit["details"]}, {"First reading", "Corrected reading"})
        self.assertTrue(all(d["urls"] == 1 for d in doc.audit["details"]))
        origins = doc.audit["batches"]
        self.assertEqual(origins[0]["files"]["hits.jsonl"],
                         read_json(self.a / "manifest.json")["files"]["hits.jsonl"])
        self.assertNotIn(str(self.root), (self.out / "audit.json").read_text(encoding="utf-8"))

    def test_canonical_link_keeps_both_original_spellings_and_matched_evidence(self):
        doc = joined(self.first, self.second)
        shared = next(r for r in doc.results if r["url"] == SITE + "shared")
        self.assertEqual(shared["hits"], [1, 5])
        self.assertEqual(shared["batches"], ["R1", "R2"])
        self.assertEqual(shared["updated_in"], ["R2"])
        self.assertEqual(shared["variants"], 2)
        self.assertEqual(doc.hits[0]["url"], PRIMARY[0].url)
        self.assertEqual(shared["sources"], ["hn"])
        self.assertEqual(shared["rrf"], round(1 / 61, 8))
        new = mentions(doc, "7.2m/s", also=["HF-27"])["observations"][0]
        self.assertEqual((new["batch"], new["original_hit"], new["hit_id"]), ("R2", 2, 5))
        self.assertEqual(new["contribution"], "new_evidence")
        self.assertEqual(mentions(doc, "7.2m/s", also=["First reading"])["total"], 0)

    def test_changing_provider_query_or_rank_alone_is_not_new_text(self):
        other = sample(PRIMARY[::-1], name="Other name", source="duckduckgo")
        doc = joined(self.first, other)
        self.assertEqual(doc.audit["collection"]["runs"][1]["new_variants"], 0)
        self.assertEqual(doc.audit["counts"]["multi_source"], 3)
        self.assertEqual([r["urls"] for r in doc.audit["term_coverage"]], [3, 3])

    def test_matching_task_keys_are_namespaced_and_pagination_stays_per_search(self):
        first = sample(PRIMARY, more=True)
        second = sample(SECONDARY)
        page2 = sample(SECONDARY, page=2)
        doc = joined(first, second, page2)
        jobs = doc.audit["jobs"]
        self.assertEqual(len(set(j["key"] for j in jobs)), 3)
        self.assertEqual(doc.audit["capped_jobs"], [jobs[0]["key"]])
        self.assertEqual(doc.hits[4]["task"], jobs[1]["key"])
        self.assertEqual(doc.audit["term_coverage"][0]["urls"], 4)

    def test_three_runs_can_be_flattened_and_rebuilt_in_order(self):
        third = sample([Item(SITE + "third", "A final edition")], name="Third")
        export(third, self.root / "c")
        original = combine([self.a, self.b])
        export(original, self.out)
        nested = combine([self.root / "c", self.out])
        flat = combine([self.root / "c", self.a, self.b])
        self.assertEqual(nested.hits, flat.hits)
        self.assertEqual(nested.results, flat.results)
        self.assertEqual(nested.audit["batches"], flat.audit["batches"])
        self.assertEqual(nested.audit["jobs"], flat.audit["jobs"])
        self.assertEqual(nested.hits[-1]["batch"], "R3")
        self.assertEqual(nested.audit["collection"], flat.audit["collection"])
        self.assertEqual(nested.audit["collection"]["runs"][-1]["updated_urls"], 1)
        export(nested, self.root / "all")
        code, raw, _ = execute("rebuild", self.root / "all", "--out", self.root / "new", "--json")
        self.assertEqual(code, 0, raw)
        self.assertEqual(load(self.root / "new").hits, nested.hits)

    def test_exported_row_addresses_are_scoped_to_an_ordered_collection(self):
        doc = combine([self.a, self.b])
        key = doc.audit["collection"]["id"]
        self.assertRegex(key, r"^[0-9a-f]{64}$")
        self.assertEqual(combine([self.a, self.b]).audit["collection"]["id"], key)
        self.assertNotEqual(combine([self.b, self.a]).audit["collection"]["id"], key)
        self.assertTrue(all(row["collection_id"] == key for row in doc.hits + doc.results))
        export(doc, self.out)
        self.assertEqual(load(self.out).audit["collection"]["id"], key)
        self.assertEqual(mentions(doc, "HF-27")["observations"][0]["collection_id"], key)
        code, raw, _ = execute("inspect", self.out, "--batch", "R2", "--json")
        self.assertEqual(code, 0)
        for row in json.loads(raw)["results"]:
            self.assertEqual(row["collection_id"], key)
            self.assertEqual(row["matching_hit"]["collection_id"], key)

    def test_conflicting_windows_preserve_original_date_decisions(self):
        item = Item(SITE + "dated", "Observation", published="2024-01-02")
        early = sample([item], until="2024-01-31")
        late = sample([item], since="2025-01-01")
        doc = joined(early, late)
        self.assertEqual([h["original_time_match"] for h in doc.hits], ["inside", "outside"])
        self.assertTrue(all(h["time_match"] == "any" for h in doc.hits))
        self.assertIn("mixed_dates", {g["code"] for g in doc.audit["gaps"]})
        self.assertEqual(doc.audit["collection"]["updated_urls"], 0)

    def test_different_languages_and_full_detail_lists_are_retained(self):
        a = sample(PRIMARY, details=[f"alpha{i}" for i in range(12)])
        b = sample([Item(SITE + "zh", "海风观测站 HF-72", "最后的 9.8 m/s")],
                   name="海风观测站", details=[f"明细{i}" for i in range(12)])
        doc = joined(a, b)
        self.assertEqual(len(doc.audit["details"]), 24)
        self.assertEqual(set(doc.audit["settings"]["languages"]), {"zh", "en"})
        self.assertIn("HF-72", {r["term"] for r in doc.audit["leads"]["items"]})
        self.assertEqual(len(doc.audit["terms"]), 2)

    def test_repeated_or_missing_inputs_fail_before_output_creation(self):
        for sources in ([self.a], [self.a, self.a]):
            code, raw, _ = execute("combine", *sources, "--out", self.out, "--json")
            self.assertEqual(code, 2, raw)
            self.assertFalse(self.out.exists())
        export(combine([self.a, self.b]), self.out)
        with self.assertRaisesRegex(ValueError, "repeats"):
            combine([self.out, self.b])

    def test_core_corruption_and_missing_manifests_are_not_silently_accepted(self):
        (self.b / "hits.jsonl").write_text("", encoding="utf-8")
        code, raw, _ = execute("combine", self.a, self.b, "--out", self.out, "--json")
        self.assertEqual(code, 2, raw)
        self.assertFalse(self.out.exists())
        export(self.second, self.b)
        (self.b / "manifest.json").unlink()
        with self.assertRaisesRegex(ValueError, "manifest"):
            combine([self.a, self.b])

    def test_empty_search_and_synthetic_reports_remain_visible(self):
        doc = joined(sample([], name="Empty"), demo(), discovery_demo())
        self.assertTrue(doc.audit["demo"])
        self.assertEqual(doc.audit["collection"]["runs"][0]["hits"], 0)
        self.assertEqual(doc.audit["counts"]["hits"], 9)
        self.assertEqual(doc.audit["counts"]["urls"], 7)
        self.assertIn("original_gaps", doc.audit["batches"][1])

    def test_import_after_combining_gets_its_own_provenance(self):
        export(combine([self.a, self.b]), self.out)
        path = self.root / "extra.jsonl"
        write_lines(path, [{"url": SITE + "shared", "title": "Station report",
                            "quote": "Additional remarks.", "locator": "page 13"}])
        doc = merge(self.out, [path])
        self.assertEqual(doc.audit["batches"][-1]["kind"], "merge")
        self.assertEqual(doc.hits[-1]["batch"], "R3")
        self.assertEqual(doc.hits[-1]["contribution"], "new_evidence")
        self.assertEqual(mentions(doc, "Additional", scope="quote")["quoted_urls"], 1)
        export(doc, self.root / "merged")
        self.assertEqual(load(self.root / "merged").hits, doc.hits)

    def test_read_after_combining_has_origin_even_when_fetch_is_denied(self):
        export(combine([self.a, self.b]), self.out)
        deny = b"User-agent: *\nDisallow: /\n"
        with (
            patch("wide_web_search.reader.public_dns"),
            patch("wide_web_search.reader.fetch", return_value=deny),
            patch("wide_web_search.reader.time.sleep"),
        ):
            doc = read_pages(self.out, ["example.org"], limit=1)
        self.assertEqual(doc.audit["batches"][-1]["kind"], "read")
        self.assertEqual(doc.audit["reads"][-1]["batch"], "R3")
        self.assertEqual(doc.audit["collection"]["runs"][-1]["hits"], 0)

    def test_inputs_remain_unmodified_and_malformed_lineage_is_rejected(self):
        before = copy.deepcopy((self.first, self.second))
        doc = joined(self.first, self.second)
        self.assertEqual((self.first, self.second), before)
        export(doc, self.out)
        audit = read_json(self.out / "audit.json")
        audit["batches"][0]["original_hits"] += 1
        write_json(self.out / "audit.json", audit)
        from wide_web_search.integrity import seal
        seal(self.out)
        with self.assertRaisesRegex(ValueError, "lineage"):
            load(self.out)

    def test_filters_never_mix_observations_of_a_single_url(self):
        export(combine([self.a, self.b]), self.out)

        def query(*options):
            code, raw, _ = execute("inspect", self.out, *options, "--json")
            self.assertEqual(code, 0, raw)
            return json.loads(raw)

        matched = query("--change", "new_evidence", "--batch", "R2")
        self.assertEqual(matched["total"], 1)
        row = matched["results"][0]
        self.assertEqual(row["matching_observations"], 1)
        self.assertEqual(row["observations"], 2)
        self.assertEqual(row["matching_hit"]["hit_id"], 5)
        self.assertIn("Corrected", row["matching_hit"]["snippet"])
        self.assertEqual(query("--batch", "R1", "--match", "Corrected")["total"], 0)
        self.assertEqual(query("--batch", "R2", "--detail", "First reading")["total"], 0)
        self.assertEqual(query("--batch", "R2", "--change", "new_url")["total"], 1)
        self.assertEqual(query("--batch", "R2", "--change", "repeat")["total"], 1)
        self.assertEqual(query("--id", row["id"], "--batch", "R2")["observations"][0]["id"], 5)
        self.assertEqual(query("--id", row["id"], "--change", "repeat")["observations"], [])
        code, raw, _ = execute(
            "mentions", self.out, "HF-27", "--batch", "R2", "--change", "new_evidence", "--json"
        )
        self.assertEqual(code, 0, raw)
        self.assertEqual(json.loads(raw)["total"], 1)
        self.assertEqual(execute("inspect", self.out, "--batch", "R9")[0], 2)
        self.assertEqual(execute("mentions", self.a, "HF-27", "--change", "repeat")[0], 2)

    def test_markdown_records_per_batch_counts_and_membership(self):
        export(combine([self.a, self.b]), self.out)
        text = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("每轮补到了什么", text)
        self.assertIn("| R2 | Station | 3 | 1 | 1 | 1 |", text)
        self.assertIn("R1 / R2", text)
        self.assertIn("补充内容 R2", text)

    def test_another_studys_checklist_cannot_erase_a_previous_automatic_lead(self):
        cfg = sample([], name="Other", details=["HF-27"])
        doc = joined(cfg, discovery_demo())
        item = next(x for x in doc.audit["leads"]["items"] if x["term"] == "HF-27")
        self.assertEqual(item["status"], "checked")
        self.assertEqual(item["returned_urls"], 4)
        self.assertEqual(item["queries"], ['海风观测站 "HF-27"'])
        self.assertEqual(item["query"], item["queries"][0])
        self.assertEqual(item["lang"], "zh")
        self.assertEqual(doc.audit["details"][0]["text"], "HF-27")
