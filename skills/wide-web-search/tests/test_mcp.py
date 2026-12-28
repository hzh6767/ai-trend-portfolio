"""Exercise MCP over the same stdio framing used by IDE and desktop clients."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_sources import EXAMPLES
from wide_web_search.engine import search
from wide_web_search.mcp import MAX_LINE, Session


def fake(cfg):
    return search(cfg, fetcher=lambda *args: EXAMPLES["wiby"])


def message(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}


class MCP(unittest.TestCase):
    def setUp(self):
        self.session = Session(runner=fake)

    def test_handshake(self):
        init = self.session.request(message("initialize", {"protocolVersion": "2025-06-18"}))
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertIsNone(
            self.session.request({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        self.assertEqual(self.session.request(message("ping"))["result"], {})
        info = self.session.request(message("tools/list"))["result"]["tools"]
        self.assertEqual(len(info), 16)
        self.assertTrue({"search_pdf_text", "search_pdf_items"} <= {x["name"] for x in info})
        self.assertEqual([t["name"] for t in info if t["annotations"]["openWorldHint"]], ["web_search"])
        combine = next(item for item in info if item["name"] == "search_combine")
        self.assertFalse(combine["annotations"]["openWorldHint"])
        self.assertIn("search_leads", {item["name"] for item in info})
        self.assertIn("search_mentions", {item["name"] for item in info})
        local = next(item for item in info if item["name"] == "search_mentions")
        self.assertFalse(local["annotations"]["openWorldHint"])
        self.assertTrue(all(item["annotations"]["readOnlyHint"] for item in info))

    def test_validation_and_unknown_methods(self):
        self.assertEqual(self.session.request(message("unknown"))["error"]["code"], -32601)
        self.assertEqual(self.session.request({})["error"]["code"], -32600)
        self.assertEqual(self.session.request(message("ping", [1]))["error"]["code"], -32602)
        for bad in (
            {"topic": "Moon", "out": "."},
            {"topic": "Moon", "mode": "exhaustive"},
            {"topic": "Moon", "sources": ["brave"]},
            {"topic": "Moon", "budget": 33},
            {"topic": "Moon", "limit": True},
            {"topic": "Moon", "sources": "wikipedia"},
            {},
        ):
            result = self.session.request(
                message("tools/call", {"name": "web_search", "arguments": bad})
            )
            self.assertTrue(result["result"]["isError"])

    def test_optional_providers_require_server_opt_in(self):
        with patch.dict(os.environ, {"TAVILY_API_KEY": "test-only"}):
            with self.assertRaises(ValueError):
                self.session.invoke("search_plan", {"topic": "Moon", "sources": ["tavily"]})
            other = Session(["tavily"])
            plan = other.invoke("search_plan", {"topic": "Moon", "sources": ["tavily"]})
            self.assertEqual(plan["sources"], ("tavily",))
            self.assertNotIn("test-only", str(plan))

    def test_calls_return_provenance(self):
        data = self.session.invoke("web_search", {"topic": "Moon", "sources": ["wiby"]})
        rid = data["run_id"]
        found = self.session.invoke("search_page", {"run_id": rid, "match": "satellite"})
        self.assertEqual(found["total"], 1)
        evidence = self.session.invoke(
            "search_evidence", {"run_id": rid, "result_id": data["results"][0]["id"]}
        )
        self.assertEqual(evidence["observations"][0]["query"], "Moon")
        self.assertEqual(
            self.session.invoke("search_audit", {"run_id": rid})["source_stats"]["wiby"]["urls"], 1
        )
        with self.assertRaises(ValueError):
            self.session.invoke("search_evidence", {"run_id": rid, "result_id": "unknown"})

    def test_supplement_supplied_snapshots_and_review_entries_without_network(self):
        seed = self.session.invoke("web_search", {"topic": "Moon", "sources": ["wiby"]})
        rss = """<rss version="2.0"><channel><title>Science</title>
        <item><link>https://example.org/m</link><title>Moon first report</title></item>
        <item><link>https://example.org/m</link><title>Moon revision</title></item>
        <item><link>https://example.org/e</link><title>Earth</title></item>
        </channel></rss>"""
        call = self.session.invoke
        with patch.object(self.session, "runner", side_effect=AssertionError("provider")), \
                patch("wide_web_search.reader.fetch", side_effect=AssertionError("fetch")):
            fresh = call("search_feeds", {"run_id": seed["run_id"], "snapshots": [rss]})
            self.assertNotEqual(seed["run_id"], fresh["run_id"])
            self.assertEqual(fresh["feed_coverage"]["examined"], 3)
            self.assertEqual(fresh["feed_coverage"]["additional_urls"], 1)
            self.assertEqual(call("search_feed_items", {"run_id": seed["run_id"]})["total"], 0)
            run = {"run_id": fresh["run_id"]}
            first = call("search_feed_items", {**run, "limit": 2})
            self.assertEqual(first["next_offset"], 2)
            skipped = call("search_feed_items", {**run, "offset": first["next_offset"]})
            self.assertEqual(skipped["items"][0]["status"], "no_match")
            self.assertIsNone(skipped["next_offset"])
            scoped = {**run, "feed": "F1#2", "feed_change": "new_url"}
            page = call("search_page", scoped)["results"][0]
            self.assertEqual(page["matching_hit"]["title"], "Moon revision")
            self.assertEqual(page["matching_observations"], 1)
            record = call("search_evidence", {**scoped, "result_id": page["id"]})
            self.assertEqual(record["total"], 1)
            self.assertEqual(record["observations"][0]["feed"]["entry"], 2)
            self.assertEqual(call("search_mentions", {**scoped, "term": "first"})["total"], 0)
            self.assertEqual(call("search_mentions", {**scoped, "term": "revision"})["total"], 1)
            self.assertEqual(call("search_feed_items", {**run, "status": "no_match"})["total"], 1)

    def test_supplied_list_pages_join_feeds_without_fetching_urls_or_mutating_the_seed(self):
        call = self.session.invoke
        seed = call("web_search", {"topic": "Moon", "sources": ["wiby"]})
        pages = [{"url": "https://example.org/index", "html": """
            <nav><a href="/archive">Moon archive</a></nav>
            <a href="/result">Moon repeat</a>
            <a href="/article">Moon report</a>
            <a href="/new">Moon orbiter</a>
            <a href="https://example.net/date">Moon abroad</a>"""}]
        rss = "<rss><channel><item><title>Moon landing</title><link>https://example.org/article</link></item></channel></rss>"
        with patch.object(self.session, "runner", side_effect=AssertionError("provider")), \
                patch("wide_web_search.reader.fetch", side_effect=AssertionError("fetch")), \
                patch("wide_web_search.reader.public_dns", side_effect=AssertionError("DNS")):
            feed = call("search_feeds", {"run_id": seed["run_id"], "snapshots": [rss]})
            before = json.dumps(self.session.runs[feed["run_id"]].audit)
            both = call("search_headlines", {"run_id": feed["run_id"], "snapshots": pages})
            self.assertEqual(before, json.dumps(self.session.runs[feed["run_id"]].audit))
            self.assertEqual(both["headline_coverage"]["matches"], 5)
            self.assertEqual(both["publisher_coverage"]["additional_urls"], 2)
            self.assertEqual(both["publisher_coverage"]["both"], 1)
            self.assertEqual(call("search_headline_items", {"run_id": feed["run_id"]})["total"], 0)
            run = {"run_id": both["run_id"]}
            first = call("search_headline_items", {**run, "limit": 2})
            self.assertEqual([x["rank"] for x in first["items"]], [1, 2])
            second = call("search_headline_items", {**run, "offset": first["next_offset"]})
            self.assertIsNone(second["next_offset"])
            self.assertEqual(second["items"][0]["title"], "Moon report")
            self.assertEqual(call("search_headline_items", {**run, "status": "pending"})["total"], 3)
            self.assertEqual(call("search_headline_items", {**run, "matched_term": "MOON"})["total"], 5)
            self.assertEqual(call("search_headline_items", {**run, "headline": "H1#1"})["total"], 1)
            self.assertEqual(call("search_page", {**run, "headline": "H1#1"})["total"], 0)
            scope = {**run, "headline": "H1#3", "publisher_group": "both"}
            row = call("search_page", scope)["results"][0]
            self.assertEqual(row["matching_observations"], 1)
            self.assertEqual(row["matching_hit"]["title"], "Moon report")
            evidence = call("search_evidence", {**scope, "result_id": row["id"]})
            self.assertEqual(evidence["total"], 1)
            self.assertEqual(evidence["observations"][0]["headline"]["entry"], 3)
            self.assertEqual(call("search_mentions", {**run, "term": "orbiter"})["total"], 0)
            self.assertEqual(call("search_mentions", {**run, "term": "landing", "publisher_group": "both"})["total"], 1)
            self.assertEqual(call("search_mentions", {**run, "term": "landing", "publisher_group": "known"})["total"], 0)


    def test_sitemap_snapshots_filter_exact_positions_without_fetching_pages_or_children(self):
        call = self.session.invoke
        seed = call("web_search", {"topic": "Moon", "sources": ["wiby"]})
        rid = seed["run_id"]
        before = json.dumps(self.session.runs[rid].audit)
        maps = [
            {"url": "https://example.org/a.xml", "text": (
                "<urlset><url><loc>https://example.org/mission/moon-orbit</loc>"
                "<lastmod>2026-01-01</lastmod></url>"
                "<url><loc>https://example.org/train</loc></url>"
                "<url><loc>https://example.org/new-moon</loc></url></urlset>"
            )},
            {"url": "https://example.org/b.xml", "text": (
                "<sitemapindex><sitemap><loc>https://example.org/other.gz</loc></sitemap></sitemapindex>"
            )},
            {"url": "https://example.org/c.txt", "text": "https://example.org/another-moon"},
        ]
        with patch.object(self.session, "runner", side_effect=AssertionError("provider")), \
                patch("wide_web_search.reader.fetch", side_effect=AssertionError("fetch")), \
                patch("wide_web_search.reader.public_dns", side_effect=AssertionError("DNS")), \
                patch("pathlib.Path.open", side_effect=AssertionError("file")):
            new = call("search_sitemaps", {"run_id": rid, "snapshots": maps})
            self.assertEqual(json.dumps(self.session.runs[rid].audit), before)
            self.assertEqual(call("search_sitemap_items", {"run_id": rid})["total"], 0)
            self.assertEqual(new["publisher_coverage"]["sitemap_only"], 3)
            self.assertEqual(new["sitemap_coverage"]["pending_maps"], 0)
            self.assertEqual(new["sitemap_coverage"]["offline_children"], 1)
            run = {"run_id": new["run_id"]}
            first = call("search_sitemap_items", {**run, "limit": 2})
            self.assertEqual([i["rank"] for i in first["items"]], [1, 3])
            last = call("search_sitemap_items", {**run, "offset": first["next_offset"]})
            self.assertIsNone(last["next_offset"])
            self.assertEqual(last["items"][0]["map_status"], "offline")
            self.assertEqual(call("search_sitemap_items", {**run, "status": "pending"})["total"], 3)
            self.assertEqual(call("search_sitemap_items", {**run, "matched_term": "Moon"})["total"], 3)
            with self.assertRaisesRegex(ValueError, "unknown matched term"):
                call("search_sitemap_items", {**run, "matched_term": "lunar"})
            self.assertEqual(call("search_page", {**run, "sitemap": "M2#1"})["total"], 0)
            scope = {**run, "sitemap": "M1#1", "publisher_group": "sitemap_only"}
            record = call("search_page", scope)["results"][0]
            self.assertEqual(record["matching_hit"]["kind"], "outbound_link")
            evidence = call("search_evidence", {**scope, "result_id": record["id"]})
            self.assertEqual(evidence["total"], 1)
            hit = evidence["observations"][0]
            self.assertEqual(hit["sitemap"]["lastmod"], "2026-01-01")
            self.assertEqual(hit["published"], "")
            self.assertEqual(hit.get("quote", ""), "")
            self.assertEqual(call("search_mentions", {**run, "term": "orbit"})["total"], 0)

    def test_sitemap_parameters_have_no_file_or_network_inputs_and_byte_limits_hold(self):
        call = self.session.invoke
        rid = call("web_search", {"topic": "Moon", "sources": ["wiby"]})["run_id"]
        entry = {"url": "https://example.org/a.xml", "text": "https://example.org/moon"}
        for bad in (
            [], [entry, entry], [entry] * 5, [entry["url"]], [{"text": "<urlset/>"}],
            [{**entry, "file": "archive.xml"}], [{**entry, "url": "https://example.org/a.xml?query=1"}],
            [{**entry, "text": "月" * 21846}], [{**entry, "text": ""}],
        ):
            with self.assertRaises(ValueError):
                call("search_sitemaps", {"run_id": rid, "snapshots": bad})
        with self.assertRaises(ValueError):
            call("search_sitemaps", {"run_id": rid, "hosts": ["example.org"], "snapshots": [entry]})
        self.assertEqual(list(self.session.runs), [rid])
        batch = [{**entry, "url": entry["url"] + str(i)} for i in range(4)]
        a = call("search_sitemaps", {"run_id": rid, "snapshots": batch})
        b = call("search_sitemaps", {"run_id": a["run_id"], "snapshots": batch})
        self.assertEqual(b["sitemap_coverage"]["files"], 8)
        with self.assertRaisesRegex(ValueError, "eight"):
            call("search_sitemaps", {"run_id": b["run_id"], "snapshots": [entry]})
        with self.assertRaisesRegex(ValueError, "eight"):
            call("search_combine", {"run_ids": [a["run_id"], b["run_id"]]})

    def test_validate_page_snapshots_and_enforce_session_limits(self):
        call = self.session.invoke
        seed = call("web_search", {"topic": "Moon", "sources": ["wiby"]})
        rid = seed["run_id"]
        item = {"url": "https://example.org/index", "html": '<a href="/probe">Moon</a>'}
        for bad in ([], [item, item], [item] * 5, [item["url"]],
                    [{"url": item["url"], "file": "snapshot.html"}], [{"html": "<p>no base"}],
                    [{**item, "unknown": 1}], [{**item, "url": "https://example.org/?q=1"}],
                    [{**item, "html": "月" * 21846}], [{**item, "html": ""}]):
            with self.assertRaises(ValueError):
                call("search_headlines", {"run_id": rid, "snapshots": bad})
        self.assertEqual(list(self.session.runs), [rid])
        pages = [{**item, "url": item["url"] + str(i)} for i in range(4)]
        one = call("search_headlines", {"run_id": rid, "snapshots": pages})
        two = call("search_headlines", {"run_id": one["run_id"], "snapshots": pages})
        self.assertEqual(two["headline_coverage"]["pages"], 8)
        with self.assertRaisesRegex(ValueError, "eight"):
            call("search_headlines", {"run_id": two["run_id"], "snapshots": [item]})
        with self.assertRaisesRegex(ValueError, "eight"):
            call("search_combine", {"run_ids": [one["run_id"], two["run_id"]]})

    def test_feed_tool_has_no_url_or_file_inputs_and_bounds_use_utf8_bytes(self):
        seed = self.session.invoke("web_search", {"topic": "Moon", "sources": ["wiby"]})
        rid = seed["run_id"]
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("request")):
            for bad in (
                {"snapshots": []}, {"snapshots": ["x"] * 5}, {"snapshots": ["月" * 21846]},
                {"snapshots": ["a" * 32768, "b" * 32769]}, {"urls": ["https://example.org/rss"]},
                {"snapshots": ["x"], "file": "feed.xml"}, {"snapshots": ["x"], "keep_all": 1},
            ):
                with self.assertRaises(ValueError):
                    self.session.invoke("search_feeds", {"run_id": rid, **bad})
            self.assertEqual(list(self.session.runs), [rid])
            text = ["https://example.org/rss", "feed.xml", "x", "y"]
            for _ in range(2):
                new = self.session.invoke("search_feeds", {"run_id": rid, "snapshots": text})
                rid = new["run_id"]
            self.assertEqual(new["feed_coverage"]["errors"], 8)
            with self.assertRaisesRegex(ValueError, "eight"):
                self.session.invoke("search_feeds", {"run_id": rid, "snapshots": ["another"]})

    def test_combine_in_memory_and_page_through_provenance(self):
        ids = [
            self.session.invoke("web_search", {"topic": q, "sources": ["wiby"]})["run_id"]
            for q in ("Moon", "Moon mission")
        ]
        with patch.object(self.session, "runner", side_effect=AssertionError("network")):
            response = self.session.invoke("search_combine", {"run_ids": ids})
        self.assertEqual(response["counts"]["hits"], 2)
        self.assertEqual(response["collection"]["shared_urls"], 1)
        rid = response["run_id"]
        self.assertEqual(len(self.session.runs), 3)
        item = {"run_id": rid, "result_id": response["results"][0]["id"]}
        first = self.session.invoke("search_evidence", {**item, "limit": 1})
        self.assertEqual((first["total"], first["next_offset"]), (2, 1))
        self.assertEqual(first["observations"][0]["batch"], "R1")
        last = self.session.invoke("search_evidence", {**item, "offset": 1})
        self.assertIsNone(last["next_offset"])
        self.assertEqual(last["observations"][0]["batch"], "R2")
        self.assertEqual(
            self.session.invoke("search_evidence", {**item, "change": "new_evidence"})["total"],
            0,
        )
        args = {"run_id": rid, "batch": "R2", "change": "repeat"}
        rows = self.session.invoke("search_page", args)
        self.assertEqual(rows["results"][0]["matching_hit"]["query"], "Moon mission")
        found = self.session.invoke("search_mentions", {**args, "term": "satellite"})
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["observations"][0]["original_hit"], 1)
        audit = self.session.invoke("search_audit", {"run_id": rid})
        self.assertEqual(audit["collection"], response["collection"])

    def test_bad_collections_do_not_evict_existing_runs(self):
        item = self.session.invoke("web_search", {"topic": "Moon", "sources": ["wiby"]})
        rid = item["run_id"]
        for ids in ([], [rid], [rid, rid], [rid, "unknown"], [rid] * 4):
            with self.assertRaises(ValueError):
                self.session.invoke("search_combine", {"run_ids": ids})
        with self.assertRaises(ValueError):
            self.session.invoke("search_page", {"run_id": rid, "batch": "R1"})
        self.assertEqual(list(self.session.runs), [rid])

    def test_search_collection_size_is_bounded_before_eviction(self):
        previous = self.session.invoke("web_search", {"topic": "Seed", "sources": ["wiby"]})
        for k in range(1, 12):
            current = self.session.invoke("web_search", {"topic": str(k), "sources": ["wiby"]})
            previous = self.session.invoke(
                "search_combine", {"run_ids": [previous["run_id"], current["run_id"]]},
            )
        self.assertEqual(len(previous["collection"]["runs"]), 12)
        extra = self.session.invoke("web_search", {"topic": "extra", "sources": ["wiby"]})
        with self.assertRaisesRegex(ValueError, "12 original"):
            self.session.invoke(
                "search_combine", {"run_ids": [previous["run_id"], extra["run_id"]]},
            )
        self.assertIn(previous["run_id"], self.session.runs)

    def test_history_is_bounded(self):
        ids = [
            self.session.invoke("web_search", {"topic": q, "sources": ["wiby"]})["run_id"]
            for q in ["Moon", "Earth", "Sun", "Star"]
        ]
        self.assertEqual(len(self.session.runs), 3)
        with self.assertRaises(ValueError):
            self.session.invoke("search_page", {"run_id": ids[0]})

    def test_newline_transport_recovers_after_bad_input(self):
        path = Path(__file__).resolve().parents[1] / "scripts" / "search.py"
        lines = [
            "not JSON",
            "x" * (MAX_LINE + 1),
            json.dumps(message("initialize")),
            '{"jsonrpc":"2.0","method":"notifications/initialized"}',
            json.dumps(
                message("tools/call", {"name": "search_plan", "arguments": {"topic": "中文"}})
            ),
            json.dumps(message("ping")),
        ]
        result = subprocess.run(
            [sys.executable, str(path), "mcp"],
            input="\n".join(lines) + "\n",
            encoding="utf8",
            capture_output=True,
            check=True,
            timeout=15,
        )
        self.assertFalse(result.stderr)
        responses = [json.loads(x) for x in result.stdout.splitlines()]
        self.assertEqual(len(responses), 5)
        self.assertEqual(responses[0]["error"]["code"], -32700)
        self.assertEqual(responses[1]["error"]["code"], -32600)
        self.assertEqual(responses[-2]["result"]["structuredContent"]["topic"], "中文")
        self.assertEqual(responses[-1]["result"], {})
