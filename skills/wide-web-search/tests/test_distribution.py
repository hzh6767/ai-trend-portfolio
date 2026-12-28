"""Reproduce the published files and exercise them outside the source checkout."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

from wide_web_search import __version__

HOME = Path(__file__).resolve().parents[1]
SKILL = f"wide-web-search-{__version__}.zip"
APP = "wide-web-search.pyz"
SUMS = "SHA256SUMS.txt"


class Distribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.dist = cls.root / "release"
        cls.invoke(HOME / "scripts/package.py", "--out", cls.dist, "--stored")

    @classmethod
    def invoke(cls, entry, *args, input_text=""):
        return subprocess.run(
            [sys.executable, "-I", str(entry), *map(str, args)],
            cwd=cls.root, input=input_text, capture_output=True,
            encoding="utf-8", check=True, timeout=40,
        ).stdout

    def test_pdf_help_separates_input_from_image_options(self):
        help_text = " ".join(self.invoke(self.dist / APP, "pdfs", "--help").split())
        self.assertIn("[--ocr LANG | --ocr-all LANG]", help_text)
        self.assertIn("[--file FILE | --text TEXT]", help_text)

    def test_release_files_have_stable_checksums(self):
        lines = []
        for filename in (SKILL, APP):
            path = self.dist / filename
            line = hashlib.sha256(path.read_bytes()).hexdigest() + "  " + filename
            print("Release archive " + line)
            lines.append(line)
            with ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(archive.namelist(), sorted(set(archive.namelist())))
                for item in archive.infolist():
                    self.assertEqual(item.compress_type, ZIP_STORED)
                    self.assertEqual(item.date_time, (2026, 1, 1, 0, 0, 0))
                    self.assertNotIn(b"\r\n", archive.read(item))
        self.assertEqual((self.dist / SUMS).read_bytes(), ("\n".join(lines) + "\n").encode())
        # On a distribution branch, also compare with the actual checked-in assets.
        published = HOME.parent.parent / "downloads" / ("wide-web-search-v" + __version__)
        if os.environ.get("GITHUB_ACTIONS") and published.is_dir():
            for name in (SKILL, APP, SUMS):
                self.assertEqual(
                    hashlib.sha256((published / name).read_bytes()).hexdigest(),
                    hashlib.sha256((self.dist / name).read_bytes()).hexdigest(),
                    name,
                )

    def test_extracted_skill_rebuilds_the_same_archives(self):
        with ZipFile(self.dist / SKILL) as archive:
            self.assertIn("wide-web-search/SKILL.md", archive.namelist())
            self.assertIn("wide-web-search/agents/openai.yaml", archive.namelist())
            self.assertIn("wide-web-search/references/releases.md", archive.namelist())
            archive.extractall(self.root / "skill folder")
        skill = self.root / "skill folder/wide-web-search"
        rebuilt = self.root / "rebuilt"
        self.invoke(skill / "scripts/package.py", "--out", rebuilt, "--stored")
        for filename in (SKILL, APP, SUMS):
            self.assertTrue((self.dist / filename).read_bytes() == (rebuilt / filename).read_bytes())
        version = self.invoke(skill / "scripts/search.py", "--version")
        self.assertEqual(version.strip(), __version__)

    def test_standalone_discovery_walkthrough(self):
        app = self.dist / APP
        folder = self.root / "测站 report"
        self.invoke(app, "demo", "--discovery", "--out", folder, "--json")
        data = json.loads(self.invoke(app, "leads", folder, "--status", "checked", "--json"))
        self.assertEqual([item["term"] for item in data["leads"]], ["HF-27", "6.5m/s"])
        self.assertEqual([item["new_matching_urls"] for item in data["leads"]], [1, 1])
        values = json.loads(self.invoke(app, "mentions", folder, "6.5m/s", "--json"))
        self.assertEqual(values["matched_urls"], 2)
        self.assertTrue(json.loads(self.invoke(app, "verify", folder, "--json"))["ok"])

    def test_offline_date_evaluator_from_the_extracted_skill(self):
        report = self.root / "sample with dates"
        destination = self.root / "date evaluator"
        with ZipFile(self.dist / SKILL) as archive:
            archive.extractall(destination)
        scripts = destination / "wide-web-search" / "scripts"
        self.invoke(scripts / "search.py", "demo", "--calendar", "--out", report)
        data = json.loads(self.invoke(scripts / "evaluate_dates.py", report, "--json"))
        overall = data["overall"]
        self.assertEqual(overall["ordinary"]["urls"], 2)
        self.assertEqual(overall["native"]["urls"], 4)
        self.assertEqual(overall["union"]["urls"], 5)
        self.assertEqual(overall["additional_urls"], 3)
        self.assertEqual(overall["known_urls_with_different_records"], 1)
        self.assertEqual(overall["additional_with_inside_date"], 1)
        self.assertEqual(overall["union"]["with_name_in_text"], 5)
        self.assertEqual(overall["union"]["with_inside_date_and_name"], 2)
        self.assertEqual(data["by_source"]["hn"]["union"]["with_inside_date"], 0)
        self.assertIn("Additional URLs 3", self.invoke(scripts / "evaluate_dates.py", report))

    def test_date_evaluator_outputs_utf8_even_when_the_pipe_uses_a_legacy_encoding(self):
        folder = self.root / "calendar-pipe"
        self.invoke(self.dist / APP, "demo", "--calendar", "--out", folder)
        code = (
            "import runpy, sys; sys.stdout.reconfigure(encoding='cp1252'); "
            "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        process = subprocess.run(
            [sys.executable, "-I", "-c", code, str(HOME / "scripts/evaluate_dates.py"), str(folder)],
            cwd=self.root, capture_output=True, check=True, timeout=40,
        )
        self.assertIn("Additional URLs 3 ·", process.stdout.decode("utf-8"))

    def test_standalone_calendar_walkthrough(self):
        app = self.dist / APP
        report = self.root / "日期 核对"
        demo = json.loads(self.invoke(app, "demo", "--calendar", "--out", report, "--json"))
        self.assertEqual(demo["date_search"]["additional_urls"], 3)
        self.assertEqual(demo["date_search"]["total"], 6)
        rows = []
        for n in range(0, 6, 2):
            segment = json.loads(self.invoke(
                app, "windows", report, "--top", "2", "--offset", n, "--json",
            ))
            self.assertEqual(segment["next_offset"], n + 2 if n < 4 else None)
            rows.extend(segment["windows"])
        self.assertEqual([w["id"] for w in rows], [f"D{n}" for n in range(1, 7)])
        self.assertEqual(rows[2]["until"], "2024-02-29")
        self.assertEqual(rows[4]["returned_dates"], {"outside": 1})
        self.assertEqual(rows[5]["updated_urls"], 1)
        changes = ["--window-change", "new_evidence", "--json"]
        updated = json.loads(self.invoke(app, "inspect", report, *changes))
        self.assertEqual(updated["total"], 1)
        record = updated["results"][0]["matching_hit"]
        self.assertEqual(record["different_fields"], ["title"])
        self.assertEqual(record["window_id"], "D6")
        found = json.loads(self.invoke(app, "mentions", report, "HF-27", *changes))
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["observations"][0]["comparison_hit_id"], record["comparison_hit_id"])
        self.assertIn("## 日期检索", (report / "report.md").read_text(encoding="utf-8"))
        args = ["--publication", "inside", "--window-only", "--window", "D3"]
        found = json.loads(self.invoke(app, "inspect", report, *args, "--json"))
        self.assertEqual(found["total"], 1)
        item = found["results"][0]
        self.assertIn("7.2 m/s", item["matching_hit"]["title"])
        observations = json.loads(self.invoke(
            app, "inspect", report, "--id", item["id"], *args, "--json",
        ))
        details = json.loads(self.invoke(app, "mentions", report, "7.2m/s", *args, "--json"))
        self.assertEqual(details["total"], 1)
        self.assertEqual(len(observations["observations"]), 1)
        self.assertEqual(details["observations"][0]["hit_id"], observations["observations"][0]["id"])
        self.assertTrue(json.loads(self.invoke(app, "verify", report, "--json"))["ok"])

    def test_standalone_combines_old_and_updated_observations(self):
        app = self.dist / APP
        first = self.root / "旧 资料"
        second = self.root / "第二次搜索"
        combined = self.root / "combined result"
        self.invoke(app, "demo", "--discovery", "--out", first)
        self.invoke(app, "demo", "--update", "--out", second)
        info = json.loads(self.invoke(app, "combine", first, second, "--out", combined, "--json"))
        self.assertEqual((info["counts"]["hits"], info["counts"]["urls"]), (9, 6))
        last = info["collection"]["runs"][1]
        self.assertEqual((last["new_urls"], last["updated_urls"], last["new_variants"]), (1, 1, 2))
        rows = json.loads(self.invoke(
            app, "inspect", combined, "--batch", "R2", "--change", "new_evidence", "--json"
        ))
        self.assertEqual(rows["total"], 1)
        self.assertIn("7.2 m/s", rows["results"][0]["matching_hit"]["snippet"])
        self.assertTrue(json.loads(self.invoke(app, "verify", combined, "--json"))["ok"])

    def test_feed_evaluation_from_extracted_skill_separates_match_and_retention(self):
        folder = self.root / "feed labels"
        with ZipFile(self.dist / SKILL) as archive:
            archive.extractall(self.root / "archive")
        skill = self.root / "archive/wide-web-search"
        tool = skill / "scripts/evaluate_feeds.py"
        self.invoke(self.dist / APP, "demo", "--feeds", "--out", folder)
        args = (tool, folder, "--labels", skill / "examples/feed-labels.json")
        data = json.loads(self.invoke(*args, "--json"))
        self.assertEqual((data["baseline_urls"], data["combined_urls"]), (2, 5))
        self.assertEqual(data["additional_urls"], 3)
        self.assertEqual(data["updated_urls"], 1)
        self.assertEqual(data["additional_with_term_match_and_snippet"], 1)
        self.assertEqual(data["labels"]["unlabeled"], 0)
        self.assertEqual(data["labels"]["term_match"]["recall"], 1)
        self.assertEqual(data["labels"]["retained"]["missed"], ["F1#4"])
        self.assertIn("Additional URLs 3", self.invoke(*args))

    def test_feed_scores_do_not_guess_missing_labels_or_accept_a_changed_snapshot(self):
        report = self.root / "label checks"
        self.invoke(self.dist / APP, "demo", "--feeds", "--out", report)
        path = self.root / "subset.json"
        args = (HOME / "scripts/evaluate_feeds.py", report, "--labels", path, "--json")
        path.write_text(json.dumps({"irrelevant": ["F1#7"]}), encoding="utf-8")
        scores = json.loads(self.invoke(*args))["labels"]
        self.assertEqual(scores["unlabeled"], 10)
        self.assertIsNone(scores["term_match"]["recall"])
        self.assertEqual(scores["term_match"]["false_positives"], ["F1#7"])
        for bad in (
            {}, {"relevant": ["F1#100"]}, {"relevant": ["F1#1", "F1#1"]},
            {"relevant": ["F1#2"], "irrelevant": ["F1#2"]},
            {"relevant": ["F1#1"], "sha256": {}},
            {"relevant": ["F1#1"], "sha256": {"F1": "0" * 64}},
        ):
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError) as err:
                self.invoke(*args)
            self.assertEqual(err.exception.returncode, 2)

    def test_standalone_publisher_pages_and_labeled_positions_from_extracted_skill(self):
        folder = self.root / "list checks"
        with ZipFile(self.dist / SKILL) as archive:
            archive.extractall(self.root / "labels")
        skill = self.root / "labels/wide-web-search"
        tool = skill / "scripts/evaluate_headlines.py"
        app = self.dist / APP
        demo = json.loads(self.invoke(app, "demo", "--headlines", "--out", folder, "--json"))
        self.assertEqual(demo["publisher_coverage"]["additional_urls"], 4)
        selected = json.loads(self.invoke(app, "inspect", folder, "--publisher-group", "both", "--json"))
        self.assertEqual(selected["results"][0]["url"], "https://example.org/data")
        row = json.loads(self.invoke(app, "headline-items", folder, "--headline", "H1#10", "--json"))
        self.assertEqual(row["items"][0]["read_status"], "pending")
        self.assertTrue(json.loads(self.invoke(app, "verify", folder, "--json"))["ok"])
        labels = skill / "examples/headline-labels.json"
        data = json.loads(self.invoke(tool, folder, "--labels", labels, "--json"))
        self.assertEqual((data["anchors"], data["eligible"], data["excluded"]), (11, 4, 7))
        self.assertEqual((data["precision"], data["recall"]), (1, 1))
        self.assertIn("Recovered 4/4", self.invoke(tool, folder, "--labels", labels))
        subset = json.loads(labels.read_text(encoding="utf-8"))["H1"]
        subset.update(eligible=[1, 6, 10], excluded=[2])
        labels.write_text(json.dumps({"H1": subset}), encoding="utf-8")
        data = json.loads(self.invoke(tool, folder, "--labels", labels, "--json"))
        self.assertEqual(data["no_saved_label"], ["H1#6"])
        self.assertEqual(data["label_only"], ["H1#1"])
        self.assertEqual(data["false_positives"], ["H1#2"])
        self.assertEqual(data["unlabeled"], 6)
        self.assertEqual(data["unlabeled_candidates"], 1)
        self.assertEqual(data["precision"], 0.5)
        self.assertEqual(data["recall"], 1 / 3)
        for change in (
            {"eligible": [0]}, {"eligible": [True]}, {"eligible": [2]}, {"excluded": [2, 2]},
            {"sha256": "0" * 64}, {"anchors": 9}, {"url": "https://example.org/other/"},
        ):
            labels.write_text(json.dumps({"H1": {**subset, **change}}), encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError) as err:
                self.invoke(tool, folder, "--labels", labels)
            self.assertEqual(err.exception.returncode, 2)

    def test_standalone_finds_the_exact_feed_correction_offline(self):
        app = self.dist / APP
        folder = self.root / "publisher feeds"
        info = json.loads(self.invoke(app, "demo", "--feeds", "--out", folder, "--json"))
        self.assertEqual(info["feed_coverage"]["examined"], 11)
        entry = json.loads(self.invoke(app, "feed-items", folder, "--feed", "F1#2", "--json"))
        self.assertEqual(entry["items"][0]["published"], "2025-07-04")
        detail = json.loads(self.invoke(app, "inspect", folder, "--feed", "F1#2", "--json"))
        self.assertIn("7.2 m/s", detail["results"][0]["matching_hit"]["snippet"])
        self.assertTrue(json.loads(self.invoke(app, "verify", folder, "--json"))["ok"])

    @unittest.skipUnless(all(shutil.which(name) for name in ("tesseract", "pdfinfo", "pdftotext", "pdftoppm")),
                         "install local OCR tools to exercise the generated fixture")
    def test_printed_fixture_runs_from_the_unpacked_skill(self):
        from wide_web_search.pdf_ocr import require_ocr

        try:
            require_ocr("eng")
        except ValueError as exc:
            self.skipTest(str(exc))
        folder = self.root / "printed"
        with ZipFile(self.dist / SKILL) as archive:
            archive.extractall(folder)
        sample = folder / "result"
        report = json.loads(self.invoke(folder/"wide-web-search/scripts/try_ocr.py", "--out", sample))
        self.assertEqual(report["before"]["expected"], 9)
        self.assertEqual(report["before"]["in_excerpts"], 3)
        self.assertGreater(report["with_ocr"]["in_excerpts"], 3)
        self.assertIn(4, report["with_ocr"]["pages_without_text"])
        content = (sample / "observations.pdf").read_bytes()
        self.assertEqual(hashlib.sha256(content).hexdigest(), report["sha256"])
        html = (sample / "review.html").read_text(encoding="utf-8")
        self.assertNotIn("@@", html)
        self.assertEqual(html.count("data:image/png;base64,"), 4)
        self.assertIn("data:application/pdf;base64,", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("https://", html)
        checked = json.loads(self.invoke(self.dist / APP, "pdf-items", sample / "with-ocr", "--has-ocr", "--json"))
        self.assertEqual(checked["total"], 1)

    def test_pdf_evaluation_distinguishes_counts_from_contexts(self):
        with ZipFile(self.dist / SKILL) as archive:
            archive.extractall(self.root / "pdf evaluator")
        skill = self.root / "pdf evaluator/wide-web-search"
        tool = skill / "scripts/evaluate_pdfs.py"
        folder = self.root / "pdf example"
        out = self.root / "pdf recovered"
        app = self.dist / APP
        self.invoke(app, "demo", "--pdfs", "--out", folder)
        labels = skill / "examples/pdf-labels.json"
        args = (tool, folder, "--labels", labels)
        data = json.loads(self.invoke(*args, "--json"))
        self.assertEqual((data["exact_counts"], data["confirmed_zero_counts"]), (21, 3))
        self.assertEqual(data["retained_contexts"], 15)
        self.assertEqual([m["page"] for m in data["missing"]], [11, 12, 13])
        self.assertEqual(data["context_recall"], 15 / 18)
        self.assertIn("Saved contexts · 15/18", self.invoke(*args))
        self.invoke(app, "pdfs", folder, "--url", "https://example.org/daily.pdf",
                    "--text", skill / "examples/pdf-daily.txt", "--recover", "8", "--out", out)
        complete = json.loads(self.invoke(tool, out, "--labels", labels, "--json"))
        self.assertEqual(complete["context_recall"], 1)
        self.assertFalse(complete["missing"])
        self.assertFalse(complete["unscored_checks"])
        self.assertEqual(json.loads(self.invoke(app, "pdf-items", out, "--needs-context", "--json"))["total"], 0)
        self.assertTrue(json.loads(self.invoke(app, "verify", out, "--json"))["ok"])
        label = json.loads(labels.read_text(encoding="utf-8"))["P3"]
        terms = {"HF-27": {"1": ["unknown"], "2": [], "3": ["mismatch"]}, "HF-99": {"1": []}}
        labels.write_text(json.dumps({"P3": {**label, "terms": terms}}), encoding="utf-8")
        report = json.loads(self.invoke(*args, "--json"))
        self.assertEqual(report["unscored_checks"], ["P1", "P2"])
        self.assertEqual(report["context_recall"], 0)
        self.assertEqual(report["count_differences"][0]["expected"], 1)
        self.assertEqual([r["reason"] for r in report["unresolved"]], ["no_text", "unchecked"])
        self.assertEqual([r["reason"] for r in report["missing"]], ["not_indexed", "context_missing"])
        for change in ({"pages": True}, {"sha256": "1"*64}, {"terms": {"HF-27": {"0": []}}},
                       {"terms": {"HF-27": {"1": [""]}}}):
            labels.write_text(json.dumps({"P3": {**label, **change}}), encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError) as err:
                self.invoke(*args)
            self.assertEqual(err.exception.returncode, 2)
        result = json.loads(self.invoke(skill / "scripts/benchmark_pdfs.py", "--cases", "1"))
        self.assertFalse(result["failed_seeds"])
        self.assertEqual(result["expected"], result["contexts"])

    def test_sitemap_evaluation_binds_each_file_and_checks_missed_terms_separately(self):
        with ZipFile(self.dist / SKILL) as archive:
            archive.extractall(self.root / "map evaluator")
        skill = self.root / "map evaluator/wide-web-search"
        tool = skill / "scripts/evaluate_sitemaps.py"
        folder = self.root / "evaluation report"
        self.invoke(self.dist / APP, "demo", "--sitemaps", "--out", folder)
        labels = skill / "examples/sitemap-labels.json"
        args = (tool, folder, "--labels", labels)
        data = json.loads(self.invoke(*args, "--json"))
        self.assertEqual(data["unscored_files"], ["M3"])
        self.assertEqual(data["articles"]["term_recall"], 1)
        self.assertEqual(data["articles"]["recovered"], 6)
        self.assertEqual(data["articles"]["excluded"], 4)
        self.assertEqual(data["children"]["recovered"], 1)
        self.assertEqual(data["children"]["excluded"], 1)
        self.assertIn("articles · recovered 6/6", self.invoke(*args))
        parts = json.loads(labels.read_text(encoding="utf-8"))
        label = parts["M1"]
        label.update(articles={"1": ["unknown"], "2": [], "8": []}, excluded=[3])
        labels.write_text(json.dumps({"M1": label}), encoding="utf-8")
        group = json.loads(self.invoke(*args, "--json"))["articles"]
        self.assertEqual(group["missing_terms"], [{"position": "M1#1", "term": "unknown"}])
        self.assertEqual(group["term_recall"], 0)
        self.assertEqual(group["missed"], ["M1#2", "M1#8"])
        self.assertEqual(group["false_positives"], ["M1#3"])
        self.assertEqual(group["no_saved_position"], ["M1#2"])
        self.assertEqual(group["excluded_after_retention"], ["M1#8"])
        self.assertEqual(group["unlabeled"], 6)
        self.assertEqual(group["unlabeled_candidates"], 4)
        self.assertEqual(group["recall"], 1 / 3)
        self.assertEqual(group["precision"], 0.5)
        for change in (
            {"entries": 4}, {"url": "https://example.org/unrelated"}, {"sha256": "0" * 64},
            {"articles": {"01": []}}, {"articles": {"1": ["Moon", "MOON"]}},
            {"articles": {"2": [False]}}, {"excluded": [True]}, {"excluded": [3, 3]},
            {"excluded": [1]}, {"children": [1]},
        ):
            labels.write_text(json.dumps({"M1": {**label, **change}}), encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError) as err:
                self.invoke(*args)
            self.assertEqual(err.exception.returncode, 2)
        labels.write_text('{"M1": {}, "M1": {}}', encoding="utf-8")
        with self.assertRaises(subprocess.CalledProcessError) as err:
            self.invoke(*args)
        self.assertIn("repeated label key", err.exception.stderr)

    def test_zipapp_previews_the_demo_and_recovers_the_first_excerpt_of_a_previous_pass(self):
        app = self.dist / APP
        folder = self.root / "补查 demo"
        data = json.loads(self.invoke(app, "demo", "--explore", "--out", folder, "--json"))
        history = data["exploration_coverage"]
        self.assertEqual((history["passes"], history["quoted_pages"], history["without_excerpts"]), (2, 4, 1))
        self.assertEqual(data["publisher_coverage"]["additional_urls"], 4)
        terms = {row["term"]: row for row in history["terms"]}
        self.assertEqual(terms["HF-27"]["excerpt_passes"], [1, 2])
        self.assertEqual(terms["HF-99"]["text_passes"], 0)
        ref = terms["HF-27"]["first_excerpt"]
        page = json.loads(self.invoke(app, "inspect", folder, "--id", ref["result_id"], "--json"))
        passage = next(row for row in page["observations"] if row["id"] == ref["hit_id"])
        self.assertIn("HF-27", passage["quote"])
        self.assertEqual(passage["kind"], "page_excerpt")
        preview = json.loads(self.invoke(app, "plan", "--from", folder, "--publisher", "example.org", "--json"))
        self.assertEqual(preview["provider_requests"], 0)
        self.assertEqual(preview["article_preview"], [])
        self.assertEqual(preview["by_host"][0]["pages_left"], 0)
        self.assertTrue(json.loads(self.invoke(app, "verify", folder, "--json"))["ok"])
        text = (folder / "report.md").read_text(encoding="utf-8")
        self.assertIn("自动补查汇总", text)
        self.assertIn(rf"{ref['result_id']} \#{ref['hit_id']}", text)

    def test_zipapp_reads_saved_sitemaps_offline_from_the_packaged_demo(self):
        app = self.dist / APP
        folder = self.root / "sitemap demo"
        data = json.loads(self.invoke(app, "demo", "--sitemaps", "--out", folder, "--json"))
        self.assertEqual(data["publisher_coverage"]["sitemap_only"], 3)
        self.assertEqual(data["sitemap_coverage"]["offline_children"], 1)
        entry = json.loads(self.invoke(app, "sitemap-items", folder, "--sitemap", "M1#10", "--json"))
        self.assertEqual(entry["total"], 1)
        self.assertEqual(entry["items"][0]["url"], "https://example.org/archive")
        first = json.loads(self.invoke(app, "inspect", folder, "--sitemap", "M1#1", "--json"))
        self.assertEqual(first["results"][0]["matching_hit"]["sitemap"]["entry"], 1)
        self.assertTrue(json.loads(self.invoke(app, "verify", folder, "--json"))["ok"])

    def test_zipapp_verifies_and_searches_its_own_offline_example(self):
        app = self.dist / APP
        folder = self.root / "wide search"
        self.assertTrue(json.loads(self.invoke(app, "demo", "--out", folder, "--json"))["demo"])
        self.assertTrue(json.loads(self.invoke(app, "verify", folder, "--json"))["ok"])
        matches = json.loads(self.invoke(app, "mentions", folder, "2025-07-03", "--json"))
        self.assertEqual(matches["matched_urls"], 1)
        self.assertEqual(matches["review_urls"], 1)
        raw = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
        info = json.loads(self.invoke(app, "mcp", input_text=raw))
        tools = {item["name"] for item in info["result"]["tools"]}
        self.assertIn("search_mentions", tools)
        self.assertIn("search_leads", tools)
        self.assertTrue({"search_feeds", "search_feed_items"} <= tools)
        self.assertTrue({"search_headlines", "search_headline_items"} <= tools)
        self.assertTrue({"search_sitemaps", "search_sitemap_items"} <= tools)
        self.assertTrue({"search_pdf_text", "search_pdf_items"} <= tools)
        self.assertEqual(len(tools), 16)
