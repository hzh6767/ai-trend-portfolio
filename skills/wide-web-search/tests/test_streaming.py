"""Check large report output without relying on the local network or a timer."""

import json
import re
import tempfile
import tracemalloc
import unittest
from pathlib import Path

from tests.test_collections import sample
from wide_web_search.demo import discovery_demo
from wide_web_search.integrity import measure
from wide_web_search.model import Item
from wide_web_search.render import html_parts, web_report
from wide_web_search.storage import encoded, write, write_chunks, write_lines


class Streaming(unittest.TestCase):
    def test_serialization_is_byte_compatible_even_with_script_delimiters(self):
        fixture = sample([Item("https://example.org/1", "Station 🌙", "提前 </script> & <b> @@DATA@@")])
        for doc in (sample([]), fixture, discovery_demo()):
            report = web_report(doc)
            match = re.search(r'<script type="application/json" id="data">(.*?)</script>', report, re.S)
            self.assertIsNotNone(match)
            original = encoded({"audit": doc.audit, "results": doc.results, "hits": doc.hits})
            original = original.replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")
            self.assertEqual(match[1], original)
            self.assertEqual(json.loads(match[1])["hits"], doc.hits)

    def test_a_row_failure_preserves_prior_file_and_removes_the_temporary_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hits.jsonl"
            write_lines(path, [{"version": 1}])
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                write_lines(path, [{"new": "first"}, {"new": float("nan")}])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_bounded_extra_memory_when_writing_a_long_multilingual_report(self):
        doc = sample([
            Item("https://example.org/station", "Station 🌙", "观测记录 & data " * 60)
            for _ in range(2000)
        ])

        def peak(fn):
            tracemalloc.start()
            try:
                fn()
                return tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.html"
            buffered = peak(lambda: write(path, web_report(doc)))
            expected = measure(path)
            streamed = peak(lambda: write_chunks(path, html_parts(doc)))
            self.assertEqual(measure(path), expected)
            print(
                f"Report writing benchmark · {len(doc.hits)} records · {expected['bytes']} bytes"
                f" · buffered {buffered} · streamed {streamed} peak additional Python bytes"
            )
            self.assertLess(streamed, buffered)
