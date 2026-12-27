import unittest

from agent_trace_analyzer import analyze


class AnalyzerTests(unittest.TestCase):
    def test_summary(self):
        result = analyze(
            [
                {"trace_id": "a", "event": "model", "started_at_ms": 0, "ended_at_ms": 10, "status": "ok"},
                {
                    "trace_id": "a",
                    "event": "tool_call",
                    "tool": "search",
                    "started_at_ms": 10,
                    "ended_at_ms": 30,
                    "status": "error",
                },
            ]
        )
        self.assertEqual(result["traces"], 1)
        self.assertEqual(result["tool_calls"], 1)
        self.assertEqual(result["error_rate"], 0.5)

    def test_negative_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            analyze([{"started_at_ms": 2, "ended_at_ms": 1}])

    def test_invalid_or_overflowed_durations_are_rejected(self):
        for value in (True, "NaN", float("inf"), 10**500):
            with self.subTest(value=value), self.assertRaises(ValueError):
                analyze([{"started_at_ms": 0, "ended_at_ms": value}])
        with self.assertRaises(ValueError):
            analyze([{"started_at_ms": -1e308, "ended_at_ms": 1e308}])

    def test_interpolated_percentiles_null_ids_and_missing_tool(self):
        result = analyze(
            iter(
                [
                    {"started_at_ms": 0, "ended_at_ms": "20", "trace_id": None},
                    {"started_at_ms": 0, "ended_at_ms": 10, "event": "tool_call", "tool": None},
                ]
            )
        )
        self.assertEqual(result["traces"], 0)
        self.assertEqual(result["tools"], {"unknown": 1})
        self.assertEqual(result["latency_ms"], {"p50": 15, "p95": 19.5, "max": 20})


if __name__ == "__main__":
    unittest.main()
