"""Evidence integrity, offline handoff and the user-facing command line."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_sources import EXAMPLES
from wide_web_search.analysis import analyze
from wide_web_search.catalog import settings
from wide_web_search.cli import main
from wide_web_search.demo import demo
from wide_web_search.engine import search
from wide_web_search.exchange import compare, external_hit, load, merge
from wide_web_search.model import Source
from wide_web_search.render import export, markdown, web_report
from wide_web_search.storage import read_json, write_lines
from wide_web_search.summary import page, summary

HOME = Path(__file__).resolve().parents[1]


def execute(*args):
    output, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(err):
        status = main(list(map(str, args)))
    return status, output.getvalue(), err.getvalue()


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.run = self.home / "run"
        self.extra = self.home / "extra.jsonl"
        self.doc = demo()
        export(self.doc, self.run)

    def test_weak_results_and_missing_searches_have_different_handoffs(self):
        cfg = settings("art", mode="quick", sources=["wiby"])
        doc = analyze(
            search(
                cfg, fetcher=lambda *_: b'[{"URL":"https://example.org/art","Title":"Online cart"}]'
            )
        )
        self.assertEqual(doc.audit["weak_web_queries"], ["art"])
        self.assertEqual(doc.audit["pending_web_queries"], [])
        weak = self.home / "weak"
        export(doc, weak)
        self.assertEqual((weak / "weak.txt").read_text().strip(), "art")
        extra = self.home / "add.jsonl"
        write_lines(extra, [{"url": "https://example.net/art", "title": "Art of the 20th century"}])
        self.assertEqual(merge(weak, [extra]).audit["weak_web_queries"], [])

    def test_exact_site_with_www_is_found(self):
        for link, missing in (
            ("https://www.example.org/", "no"),
            ("https://other.example.org/", "yes"),
        ):
            cfg = settings("Moon", mode="quick", sources=["wiby"], sites=["www.example.org"])
            raw = json.dumps([{"URL": link, "Title": "Moon"}]).encode()
            doc = analyze(search(cfg, fetcher=lambda _, __, value=raw: value))
            self.assertEqual(
                "site_missing" in {g["code"] for g in doc.audit["gaps"]}, missing == "yes"
            )

    def test_demo_remains_identifiable_after_an_offline_merge(self):
        output = self.home / "combined"
        status, raw, _ = execute(
            "merge", self.run, HOME / "examples" / "extra.jsonl", "--out", output, "--json"
        )
        self.assertEqual(status, 0)
        self.assertTrue(json.loads(raw)["demo"])
        self.assertEqual(json.loads(raw)["counts"]["details_missing"], 0)
        self.assertIn("虚构演示", (output / "report.md").read_text(encoding="utf-8"))

    def test_output_roundtrip_and_provenance(self):
        self.assertEqual(
            set(x.name for x in self.run.iterdir()),
            {
                "audit.json",
                "manifest.json",
                "hits.jsonl",
                "results.jsonl",
                "report.md",
                "report.html",
                "queries.txt",
                "pending.txt",
                "weak.txt",
            },
        )
        other = load(self.run)
        self.assertEqual(self.doc.results, other.results)
        self.assertEqual(self.doc.hits, other.hits)
        self.assertEqual(other.audit["counts"]["multi_source"], 1)
        merged = next(r for r in other.results if len(r["sources"]) == 2)
        self.assertEqual(len(merged["hits"]), 2)
        self.assertEqual(len(merged["titles"]), 2)
        self.assertEqual(len(other.results), 2)
        self.assertAlmostEqual(merged["rrf"], 2 / 61, places=7)
        self.assertNotIn("utm_source", merged["url"])
        self.assertTrue(any("utm_source" in item["url"] for item in other.hits))
        self.assertEqual(len({item["result_id"] for item in other.hits}), 2)

    def test_repeated_queries_do_not_multiply_one_source_score(self):
        cfg = settings("moon", mode="quick", sources=["hn"], aliases=["Moon records"])
        with patch("wide_web_search.engine.SOURCES", {"hn": Source("HN", "community", 0)}):
            doc = analyze(search(cfg, fetcher=lambda *args: EXAMPLES["hn"]))
        self.assertEqual(len(doc.results), 1)
        self.assertAlmostEqual(doc.results[0]["rrf"], 1 / 61, places=7)
        self.assertEqual(len(doc.results[0]["hits"]), 2)

    def test_manual_excerpts_and_alternative_titles(self):
        row = {
            "title": "Different title",
            "url": "https://example.org/wind",
            "quote": "Short quote",
            "locator": "section 3",
            "source": "native-news",
        }
        write_lines(self.extra, [row])
        added = merge(self.run, [self.extra])
        self.assertEqual(len(added.results), 2)
        self.assertEqual(len(added.hits), 4)
        self.assertIn("Short quote", markdown(added))
        self.assertIn("section 3", markdown(added))
        self.assertEqual(added.audit["counts"]["imported"], 1)
        self.assertEqual(page(added, 5, match="short quote")["total"], 1)
        self.assertEqual(added.results[0]["id"], self.doc.results[0]["id"])

    def test_reject_bad_external_files_before_creating_output(self):
        self.extra.write_text(
            '{"url":"https://example.org","title":"a"}\nnot json\n', encoding="utf8"
        )
        with self.assertRaisesRegex(ValueError, "extra.jsonl:2"):
            merge(self.run, [self.extra])
        folder = self.home / "merged"
        self.assertEqual(execute("merge", self.run, self.extra, "--out", folder)[0], 2)
        self.assertFalse(folder.exists())
        self.assertEqual(len(load(self.run).hits), 3)

    def test_external_validation(self):
        for row in (
            {"url": "file:///x", "title": "Title"},
            {"url": "https://example.com", "quote": "no source location"},
            {"title": "X", "url": "https://example.com", "rank": 0},
            {"title": "X", "url": "https://example.com", "quote": "quote"},
            {"title": "X", "url": "https://example.com", "source": "fake\nprovider"},
            {"title": "", "url": "https://example.com"},
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                external_hit(row, "Moon", 1)

    def test_diff_distinguishes_added_changed_and_absent(self):
        write_lines(
            self.extra,
            [
                {"url": "https://example.org/wind", "title": "Updated explanation"},
                {"url": "https://example.net/new", "title": "A new publication"},
            ],
        )
        new = merge(self.run, [self.extra])
        forward = compare(self.doc, new)
        self.assertEqual(len(forward["added"]), 1)
        self.assertEqual(len(forward["not_seen"]), 0)
        self.assertEqual(len(forward["changed_evidence"]), 1)
        backward = compare(new, self.doc)
        self.assertEqual(len(backward["not_seen"]), 1)
        self.assertFalse(compare(new, new)["changed_evidence"])

    def test_title_repeats_kept_separate(self):
        self.assertEqual(len(self.doc.results), 2)
        self.assertEqual(self.doc.results[1]["same_title_as"], self.doc.results[0]["id"])

    def test_truncated_hit_file_is_not_accepted(self):
        (self.run / "hits.jsonl").write_text("", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            load(self.run)

    def test_injection_never_becomes_html_or_markdown(self):
        attack = '</script><script>location="https://invalid.invalid"</script>'
        write_lines(
            self.extra,
            [
                {
                    "title": attack,
                    "url": "https://example.com/weird(1)",
                    "snippet": "[click](javascript:alert(1)) <img src=x onerror=alert(1)>",
                }
            ],
        )
        doc = merge(self.run, [self.extra])
        web = web_report(doc)
        self.assertNotIn(attack, web)
        self.assertNotIn("<img src=x", web)
        self.assertEqual(web.count("<script"), 2)
        self.assertIn(r"\u003c/script", web)
        self.assertNotIn("<img src=x", markdown(doc))
        self.assertNotIn("[click](javascript:", markdown(doc))
        self.assertIn("weird%281%29", markdown(doc))

    def test_inline_script_matches_csp(self):
        web = web_report(self.doc)
        code = re.search(r"<script>(.*?)</script>", web, re.DOTALL).group(1)
        digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + digest + "'", web)
        self.assertIn("default-src 'none'", web)
        self.assertNotIn("innerHTML", code)
        self.assertNotIn("fetch(", code)

    def test_summary_is_a_view_not_a_cutoff(self):
        first = summary(self.doc, 1)
        self.assertEqual(first["next_offset"], 1)
        self.assertEqual(first["total"], 2)
        self.assertEqual(page(self.doc, 1, 1)["next_offset"], None)
        self.assertEqual(len(self.doc.hits), 3)


class CLI(unittest.TestCase):
    def test_help_and_version_outside_repo(self):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                [sys.executable, str(HOME / "scripts/search.py"), "--version"],
                cwd=folder,
                capture_output=True,
                text=True,
                check=True,
            )
        self.assertRegex(result.stdout, r"^\d+\.\d+\.\d+")

    def test_json_plan_offline(self):
        status, out, err = execute(
            "plan", "月球", "--alias", "Moon", "--site", "nasa.gov", "--json"
        )
        self.assertEqual(status, 0)
        self.assertEqual(err, "")
        self.assertIn("月球 site:nasa.gov", json.loads(out)["web_queries"])

    def test_invalid_usage_is_json(self):
        for args in (
            ("plan",),
            ("plan", "X", "--budget", "0"),
            ("search", "X", "--top", "0"),
            ("search", "X", "--badoption"),
            ("search", "X", "--mode", "wrong"),
            ("search", "X", "--workers", "9"),
            ("search", "X", "--sites", "invalid"),
        ):
            status, out, err = execute(*args, "--json")
            self.assertEqual(status, 2)
            self.assertTrue(json.loads(out)["error"])
            self.assertFalse(err)

    def test_missing_keys_return_gaps_without_network(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            status, out, _ = execute(
                "search", "Moon", "--sources", "tavily", "--out", folder, "--json"
            )
            self.assertEqual(status, 3)
            self.assertIn("not_configured", out)
            self.assertEqual(json.loads(out)["attempts"], 0)
            self.assertTrue((Path(folder) / "report.md").exists())
            self.assertEqual(execute("search", "Sun", "--sources", "tavily", "--out", folder)[0], 2)
            self.assertEqual(execute("search", "--resume", folder, "--budget", 1, "--json")[0], 3)
            self.assertEqual(execute("search", "Sun", "--resume", folder, "--json")[0], 2)

    def test_strict_preserves_partial_report(self):
        with tempfile.TemporaryDirectory() as folder:
            status, out, _ = execute("demo", "--out", folder, "--strict", "--json")
            self.assertEqual(status, 4)
            self.assertTrue(json.loads(out)["demo"])
            self.assertTrue(read_json(Path(folder) / "audit.json")["gaps"])
            self.assertEqual(execute("diff", folder, folder, "--json")[0], 0)

    def test_saved_inspection_page_and_id(self):
        with tempfile.TemporaryDirectory() as folder:
            execute("demo", "--out", folder, "--json")
            status, out, _ = execute("inspect", folder, "--match", "example.org", "--json")
            self.assertEqual(status, 0)
            result = json.loads(out)
            self.assertEqual(result["total"], 1)
            status, out, _ = execute(
                "inspect", folder, "--id", result["results"][0]["id"], "--json"
            )
            self.assertEqual(status, 0)
            self.assertEqual(len(json.loads(out)["observations"]), 2)
            self.assertEqual(execute("inspect", folder, "--id", "absent")[0], 2)
            self.assertEqual(execute("inspect", folder, "--offset", -2)[0], 2)

    def test_demo_does_not_open_network(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network call")),
        ):
            self.assertEqual(execute("demo", "--out", folder, "--json")[0], 0)
            self.assertIn("wikipedia", execute("sources")[1])
            self.assertEqual(execute("plan", "Moon")[0], 0)
