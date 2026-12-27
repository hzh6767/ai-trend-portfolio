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
        self.assertEqual(len(info), 7)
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
