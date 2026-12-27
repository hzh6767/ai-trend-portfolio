"""Reproduce the published files and exercise them outside the source checkout."""

import hashlib
import json
import os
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
        self.assertEqual(len(tools), 8)
