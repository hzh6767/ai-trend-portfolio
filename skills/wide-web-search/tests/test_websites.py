"""Bounded website discovery with recorded Wikidata provenance. Offline fixtures only."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from wide_web_search.analysis import analyze
from wide_web_search.catalog import SOURCES, settings
from wide_web_search.endpoints import request_for
from wide_web_search.engine import search
from wide_web_search.exchange import load, merge
from wide_web_search.model import Entity, Question, Task
from wide_web_search.parsers import parse
from wide_web_search.planner import websites
from wide_web_search.render import export, markdown, web_report
from wide_web_search.storage import write_lines
from wide_web_search.summary import page
from wide_web_search.transport import FetchError

SITE = "https://gallery.example/"
ENTITY_URL = "https://www.wikidata.org/wiki/Q2"
QUERY = Task(
    "wikidata",
    Question("Gallery", "en", "website", ENTITY_URL),
    1,
    10,
    Entity("Q2", "画廊", "Gallery in a city", 2),
)


def claim(url, rank="normal"):
    return {
        "mainsnak": {
            "snaktype": "value",
            "property": "P856",
            "datatype": "url",
            "datavalue": {"value": url, "type": "string"},
        },
        "rank": rank,
    }


def response(records):
    return json.dumps({"claims": {"P856": records}}).encode()


class CandidateLinks(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(SOURCES, {"wikidata": replace(SOURCES["wikidata"], interval=0)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = []
        self.cfg = settings("Gallery", sources=["wikidata"], mode="quick")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def fetch(self, spec, timeout):
        parts = urlsplit(spec.url)
        self.assertEqual((parts.scheme, parts.netloc), ("https", "www.wikidata.org"))
        params = parse_qs(parts.query)
        self.calls.append(params)
        if params["action"] == ["wbsearchentities"]:
            return json.dumps(
                {
                    "search": [
                        {"id": "Q1", "label": "Gallery", "description": "An unrelated entity"},
                        {"id": "Q2", "label": "画廊", "description": "Gallery in a city"},
                        {"id": "Q3", "label": "Another gallery"},
                    ]
                }
            ).encode()
        self.assertEqual(params["action"], ["wbgetclaims"])
        self.assertEqual(params["property"], ["P856"])
        return response([claim(SITE)]) if params["entity"] == ["Q2"] else b'{"claims":[]}'

    def test_second_candidate_keeps_source_without_fetching_target(self):
        doc = analyze(search(self.cfg, fetcher=self.fetch))
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(doc.audit["counts"]["website_candidates"], 1)
        hit = next(h for h in doc.hits if h["kind"] == "website_candidate")
        self.assertEqual(hit["via"], ENTITY_URL)
        self.assertEqual(hit["url"], SITE)
        self.assertEqual(hit["entity"]["position"], 2)
        item = page(doc, match="P856")["results"][0]
        self.assertEqual(item["match_type"], "link_only")
        self.assertEqual(item["website_for"], [ENTITY_URL])
        self.assertEqual(page(doc, match="Q2")["total"], 2)
        self.assertIn("Wikidata 候选官网", markdown(doc))
        self.assertIn("Website candidates", web_report(doc))
        self.assertIn("web_missing", {g["code"] for g in doc.audit["gaps"]})

    def test_budget_resume_and_repeat(self):
        folder = self.root / "run"
        run = search(replace(self.cfg, budget=1), folder=folder, fetcher=self.fetch)
        self.assertEqual([r["reason"] for r in run.rows], ["", "budget", "budget"])
        run = search(self.cfg, folder=folder, fetcher=self.fetch, resume=True)
        self.assertEqual(run.attempts, 2)
        doc = analyze(run)
        export(doc, folder)
        self.assertEqual(load(folder).results, doc.results)
        run = search(self.cfg, folder=folder, fetcher=self.fetch, resume=True)
        self.assertEqual(run.attempts, 0)
        self.assertEqual(analyze(run).results, doc.results)
        self.assertEqual(len({j["key"] for j in run.rows}), 3)

    def test_late_alias_cannot_evict_an_earlier_candidate_on_resume(self):
        folder = self.root / "shifted"
        cfg = replace(self.cfg, aliases=("New name",))
        failed = True

        def fetch(spec, timeout):
            query = parse_qs(urlsplit(spec.url).query)
            if query.get("search") == ["New name"]:
                if failed:
                    raise FetchError("temporary")
                return b'{"search":[{"id":"Q42","label":"Other"}]}'
            if query.get("entity") == ["Q42"]:
                return response([claim("https://other.example")])
            return self.fetch(spec, timeout)

        first = analyze(search(cfg, folder=folder, fetcher=fetch))
        self.assertIn(SITE, {r["url"] for r in first.results})
        failed = False
        second = analyze(search(cfg, folder=folder, fetcher=fetch, resume=True))
        self.assertEqual(second.audit["attempts"], 2)
        self.assertEqual(second.audit["counts"]["website_candidates"], 2)
        self.assertTrue({r["id"] for r in first.results} <= {r["id"] for r in second.results})
        self.assertTrue(
            any(
                j["cached"] and j.get("entity", {}).get("qid") == "Q2" for j in second.audit["jobs"]
            )
        )

    def test_no_expand_has_no_followup(self):
        run = search(replace(self.cfg, expand=False), fetcher=self.fetch)
        self.assertEqual(len(run.rows), 1)
        self.assertEqual(len(self.calls), 1)

    def test_separate_observations_survive_direct_hit(self):
        entry = self.root / "entry"
        original = analyze(search(self.cfg, fetcher=self.fetch))
        export(original, entry)
        other = self.root / "other.jsonl"
        write_lines(
            other,
            [{"title": "Publisher title", "url": SITE, "quote": "A passage", "locator": "About"}],
        )
        combined = merge(entry, [other])
        record = next(r for r in combined.results if r["url"] == SITE)
        self.assertEqual(record["kind"], "user_excerpt")
        self.assertEqual(record["title"], "Publisher title")
        self.assertEqual(record["website_for"], [ENTITY_URL])
        self.assertEqual(record["via"], "")
        self.assertEqual(len(record["hits"]), 2)
        self.assertEqual(page(combined, match="P856")["total"], 1)

    def test_claims_preferred_first_without_duplicate_or_deprecated_links(self):
        data = [
            claim(SITE),
            claim("https://old.example/", "deprecated"),
            claim("https://main.example/", "preferred"),
            claim(SITE),
            claim("file:///tmp/example"),
            {"mainsnak": {"property": "P856", "snaktype": "novalue"}},
            {"mainsnak": {"property": "P31", "snaktype": "value"}},
        ]
        batch = parse(QUERY, response(data))
        self.assertEqual([h.url for h in batch.items], ["https://main.example/", SITE])
        self.assertEqual(batch.dropped, 2)
        self.assertTrue(all(h.via == ENTITY_URL for h in batch.items))
        clipped = parse(replace(QUERY, size=1), response(data))
        self.assertTrue(clipped.more)
        self.assertIn("page_clipped", clipped.warnings)

    def test_missing_claims_are_empty_only_for_recognized_responses(self):
        for raw in (b'{"claims":{}}', b'{"claims":[]}', response([])):
            self.assertFalse(parse(QUERY, raw).items)
        for raw in (b"{}", b'{"error":{}}', b'{"claims":{"P856":42}}', response([claim(16)])):
            with self.subTest(raw=raw), self.assertRaises(FetchError):
                parse(QUERY, raw)

    def test_directory_requests_cannot_change_provider(self):
        with self.assertRaises(ValueError):
            Entity("Q1&other=2", "bad", "", 1)
        for task in (replace(QUERY, source="wikipedia"), replace(QUERY, page=2)):
            with self.assertRaises(FetchError):
                request_for(task, ("en",))
        row = dict(
            source="wikidata",
            text="Unknown",
            lang="en",
            items=[
                dict(url=ENTITY_URL + "?extra=1", title="A"),
                dict(url="https://elsewhere.example/wiki/Q4", title="B"),
            ],
        )
        self.assertEqual(websites(self.cfg, [row]), [])

    def test_repeated_entities_across_aliases_have_one_job_and_bounded_cost(self):
        rows = [
            dict(
                source="wikidata",
                text=f"Name {n}",
                lang="en",
                items=[
                    dict(url=f"https://www.wikidata.org/wiki/Q{i}", title=str(i))
                    for i in (n, n + 1, n + 2)
                ],
            )
            for n in range(1, 13)
        ]
        for mode, limit in (("quick", 2), ("deep", 4), ("exhaustive", 8)):
            tasks = websites(replace(self.cfg, mode=mode), rows)
            self.assertEqual(len(tasks), limit)
            self.assertEqual(len({t.key for t in tasks}), limit)
        self.assertEqual(len(websites(self.cfg, [rows[0]] * 4)), 2)
