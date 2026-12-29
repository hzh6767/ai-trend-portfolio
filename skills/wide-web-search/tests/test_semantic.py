"""The normal test suite uses no model files, network calls or native dependencies."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_collections import PRIMARY, SECONDARY, joined, sample
from tests.test_export import execute
from tests.test_history import hn
from wide_web_search import semantic
from wide_web_search.exchange import load
from wide_web_search.mcp import Session
from wide_web_search.model import Item
from wide_web_search.render import export
from wide_web_search.summary import page, summary


class Reranking(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.start = self.root / "first"
        export(sample(PRIMARY), self.start)

    def test_weights_are_verified_before_discovery_or_import(self):
        (self.root / "tokenizer.json").write_text("not the expected file")
        with patch("wide_web_search.cli.search") as run:
            status, out, _ = execute("search", "example", "--encoder", self.root, "--json")
        self.assertEqual(status, 2)
        self.assertIn("checksum", json.loads(out)["error"])
        run.assert_not_called()

    def test_scores_survive_offline_replay_and_no_path_is_saved(self):
        target = self.root / "new"
        with patch.object(semantic, "Encoder") as model:
            model.return_value.similarities.return_value = [0.4, 0.3, 0.75]
            code, raw, _ = execute(
                "rebuild",
                self.start,
                "--encoder",
                self.root / "never-export-this",
                "--out",
                target,
                "--json",
            )
        self.assertEqual(code, 0, raw)
        info = json.loads(raw)
        self.assertEqual(info["semantic"]["scored"], 3)
        self.assertNotIn("scores", info["semantic"])
        self.assertNotIn("never-export-this", (target / "audit.json").read_text())
        before = list(map(json.loads, (target / "results.jsonl").read_text().splitlines()))
        with patch.object(semantic, "Encoder", side_effect=AssertionError("no model required")):
            doc = load(target)
            self.assertEqual(doc.results, before)
            self.assertEqual(doc.audit["semantic"]["dimensions"], 384)
        self.assertNotIn("semantic", load(self.start).audit)

    def test_only_unchanged_text_is_reused_and_mixed_topics_are_exempt(self):
        with patch.object(semantic, "Encoder") as model, semantic.activate("local"):
            model.return_value.similarities.return_value = [0.5, 0.4, 0.3]
            first = load(self.start)
            model.return_value.similarities.return_value = [0.1, 0.2, 0.3]
            second = sample(SECONDARY)
        self.assertEqual(joined(first, second).audit["semantic"]["scored"], 4)
        self.assertNotIn("semantic", joined(first, sample(SECONDARY, "Solar")).audit)
        changed = sample([Item("https://new.example/", "Station extra", "New text")])
        self.assertEqual(joined(first, changed).audit["semantic"]["unscored"], 1)

    def test_cross_language_rescue_is_reversible(self):
        rows = [
            Item("https://a.example/", "太阳能电池", "光伏产品的制造商公司"),
            Item("https://b.example/", "Alternative source", "renewable power"),
        ]
        with patch.object(semantic, "Encoder") as model, semantic.activate("local"):
            model.return_value.similarities.return_value = [0.88, 0.88]
            doc = sample(rows, "太阳能电池")
        self.assertEqual(doc.audit["semantic"]["rescued"], 1)
        self.assertEqual(page(doc, focus="recommended")["total"], 2)
        self.assertEqual(sum(doc.audit["focus"]["levels"].values()), 2)
        self.assertTrue(any("vector_context" in r["focus"]["signals"] for r in doc.results))

    def test_encoders_cannot_be_selected_by_an_mcp_caller(self):
        session = Session()
        with self.assertRaises(ValueError):
            session.invoke("web_search", {"topic": "Station", "encoder": "unsafe"})
        with patch.object(semantic, "Encoder") as model, semantic.activate("local"):
            model.return_value.similarities.return_value = [float("nan")] * 3
            with self.assertRaisesRegex(ValueError, "sentence score"):
                load(self.start)

    def test_distinct_filter_runs_after_search_in_cli_and_mcp(self):
        rows = [
            Item(
                f"https://{x}.example/{x}",
                "Station publishes a regional weather survey",
                "The team is conducting monthly climate measurements across northern regions.",
            )
            for x in ("a", "b")
        ]
        doc = sample(rows)
        self.assertEqual(summary(doc)["corroboration"]["copies"], 1)
        api = Session()
        run = api.remember(doc, 10)
        self.assertEqual(
            api.invoke("search_page", {"run_id": run["run_id"], "distinct": True})["total"], 1
        )
        audit = api.invoke("search_audit", {"run_id": run["run_id"]})
        self.assertIn("checks", audit["corroboration"])
        folder = self.root / "copies"
        export(doc, folder)
        copy = next(r for r in doc.results if r.get("same_content_as"))
        code, out, _ = execute("inspect", folder, "--distinct", "--match", copy["url"], "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["results"][0]["url"], copy["url"])

    def test_cli_update_preview_and_second_pass(self):
        source = self.root / "base"
        export(sample(PRIMARY, expand=False), source)
        target = self.root / "added"
        with patch(
            "wide_web_search.history.fetch",
            return_value=hn("Orbital facility", url="https://example.org/new"),
        ) as fetch:
            cmd = ["update", source, "--alias", "Orbital facility", "--json", "--out", target]
            code, raw, _ = execute(*cmd, "--dry-run")
            self.assertEqual(code, 0, raw)
            self.assertEqual(json.loads(raw)["reused"], 1)
            fetch.assert_not_called()
            self.assertFalse(target.exists())
            code, raw, _ = execute(*cmd)
            self.assertEqual(code, 0, raw)
            self.assertEqual(json.loads(raw)["history"]["new_urls"], 1)
            self.assertEqual(fetch.call_count, 1)
            code, raw, _ = execute("update", target, "--out", self.root / "again", "--json")
            self.assertEqual(code, 0, raw)
            self.assertEqual(json.loads(raw)["history"]["attempts"], 0)
            self.assertEqual(fetch.call_count, 1)
