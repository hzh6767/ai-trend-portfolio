"""Saved evidence and regenerated reports must agree with their source bytes."""

import hashlib
import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from tests.test_export import execute
from wide_web_search.catalog import settings
from wide_web_search.demo import demo
from wide_web_search.exchange import MAX_LINES, load, merge
from wide_web_search.integrity import FILES, MANIFEST, verify
from wide_web_search.model import VERSION, utc
from wide_web_search.planner import seeds
from wide_web_search.render import export
from wide_web_search.storage import read_json, write_json, write_lines


class SavedReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "demo"
        self.dest = self.root / "rebuilt"
        self.doc = demo()
        export(self.doc, self.folder)

    def test_manifest_covers_each_exported_file_and_is_verifiable_offline(self):
        manifest = read_json(self.folder / MANIFEST)
        self.assertEqual(set(manifest["files"]), set(FILES))
        self.assertEqual(len(FILES), 8)
        for filename, facts in manifest["files"].items():
            raw = (self.folder / filename).read_bytes()
            self.assertEqual(facts, {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            status, raw, _ = execute("verify", self.folder, "--json")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(raw)["status"], "verified")
        self.assertNotIn("manifest_version", self.doc.audit)

    def test_same_size_change_in_evidence_stops_reanalysis(self):
        path = self.folder / "hits.jsonl"
        original = path.read_bytes()
        changed = original.replace(b"/wind", b"/sand", 1)
        self.assertNotEqual(original, changed)
        self.assertEqual(len(original), len(changed))
        path.write_bytes(changed)
        status, raw, _ = execute("verify", self.folder, "--json")
        self.assertEqual(status, 5)
        self.assertEqual(json.loads(raw)["files"]["hits.jsonl"], "changed")
        with self.assertRaisesRegex(ValueError, "hits.jsonl"):
            load(self.folder)
        self.assertEqual(execute("rebuild", self.folder, "--out", self.dest, "--json")[0], 2)
        self.assertFalse(self.dest.exists())

    def test_mixed_generation_is_detected_even_with_the_same_hit_count(self):
        audit = read_json(self.folder / "audit.json")
        audit["settings"]["topic"] = "Different subject"
        write_json(self.folder / "audit.json", audit)
        self.assertEqual(verify(self.folder)["files"]["audit.json"], "changed")
        with self.assertRaisesRegex(ValueError, "audit.json"):
            load(self.folder)

    def test_rebuild_uses_verified_input_and_leaves_a_damaged_view_in_place(self):
        (self.folder / "report.html").write_text("incomplete view", encoding="utf-8")
        (self.folder / "pending.txt").unlink()
        report = verify(self.folder)
        self.assertEqual(report["files"]["pending.txt"], "missing")
        self.assertEqual(report["files"]["report.html"], "changed")
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            status, _, err = execute("rebuild", self.folder, "--out", self.dest, "--json")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(verify(self.dest)["ok"])
        self.assertEqual(load(self.dest).results, self.doc.results)
        self.assertFalse((self.folder / "pending.txt").exists())
        self.assertEqual((self.folder / "report.html").read_text(encoding="utf-8"), "incomplete view")
        self.assertEqual(execute("rebuild", self.folder, "--out", self.folder, "--json")[0], 2)

    def test_an_interrupted_export_has_no_valid_manifest(self):
        with (
            patch("wide_web_search.render.seal", side_effect=OSError("interrupted")),
            self.assertRaises(OSError),
        ):
            export(self.doc, self.dest)
        self.assertEqual(verify(self.dest)["status"], "missing_manifest")
        with self.assertRaisesRegex(ValueError, "manifest"):
            load(self.dest)

    def test_legacy_reports_can_be_read_but_not_mislabeled_as_verified(self):
        (self.folder / MANIFEST).unlink()
        audit = read_json(self.folder / "audit.json")
        audit.pop("manifest_version")
        write_json(self.folder / "audit.json", audit)
        self.assertEqual(load(self.folder).hits, self.doc.hits)
        self.assertEqual(execute("verify", self.folder, "--json")[0], 5)
        self.assertEqual(execute("rebuild", self.folder, "--out", self.dest, "--json")[0], 0)
        self.assertTrue(verify(self.dest)["ok"])

    def test_invalid_and_partial_manifests(self):
        path = self.folder / MANIFEST
        raw = read_json(path)
        del raw["files"]["queries.txt"]
        raw["files"]["unrelated-file"] = {}
        write_json(path, raw)
        report = verify(self.folder)
        self.assertEqual(report["files"]["queries.txt"], "missing_entry")
        self.assertNotIn("unrelated-file", report["files"])
        self.assertEqual(load(self.folder).hits, self.doc.hits)
        for value in ["{", "[]", " " * 65537, '{"schema":true,"files":{}}']:
            path.write_text(value, encoding="utf-8")
            self.assertEqual(verify(self.folder)["status"], "invalid_manifest")
            with self.assertRaises(ValueError):
                load(self.folder)

    def test_original_provider_hits_do_not_use_the_supplementary_limit(self):
        path = self.root / "extra.jsonl"
        write_lines(path, [{"url": "https://example.org/new", "title": "Additional detail"}])
        with patch("wide_web_search.exchange.MAX_LINES", 1):
            added = merge(self.folder, [path])
            self.assertEqual(len(added.hits), 4)
            export(added, self.dest)
            with self.assertRaisesRegex(ValueError, "supplementary"):
                merge(self.dest, [path])


class LargeProviderBatch(unittest.TestCase):
    def test_more_than_twenty_thousand_saved_provider_rows_round_trip(self):
        cfg = settings("Sample", mode="quick", sources=["hn"], expand=False)
        total = MAX_LINES + 1
        audit = {
            "version": VERSION,
            "settings": asdict(cfg),
            "started": utc(),
            "finished": utc(),
            "terms": [asdict(item) for item in seeds(cfg)],
            "followups": [],
            "jobs": [],
            "attempts": 0,
            "counts": {"hits": total},
        }
        row = {
            "title": "Sample",
            "url": "https://example.org/item",
            "source": "hn",
            "category": "community",
            "query": "Sample",
            "rank": 1,
            "kind": "search_result",
            "task": "offline",
            "fetched_at": utc(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write_json(folder / "audit.json", audit)
            write_lines(folder / "hits.jsonl", (row for _ in range(total)))
            doc = load(folder)
            self.assertEqual(len(doc.hits), total)
            self.assertEqual(len(doc.results), 1)
            self.assertEqual(doc.results[0]["hits"][-1], total)
            export(doc, folder / "output")
            self.assertTrue(verify(folder / "output")["ok"])
            reloaded = load(folder / "output")
            self.assertEqual(reloaded.results, doc.results)
            self.assertEqual(reloaded.hits[-1]["id"], total)
