"""Exercise optional PDF conversion, bounded pipes and cleanup without a network."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from wide_web_search.pdf_extract import _convert, extract
from wide_web_search.transport import FetchError


def sample():
    """Generate a tiny original document with a blank middle page."""
    shared = b"/Type /Page /Parent 2 0 R /Resources << /Font << /F1 6 0 R >> >>"
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 3 /MediaBox [0 0 450 700] /Kids [3 0 R 4 0 R 5 0 R] >>",
        b"<< " + shared + b" /Contents 7 0 R >>",
        b"<< " + shared + b" >>",
        b"<< " + shared + b" /Contents 8 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for phrase in (b"HF-27 initial 6.5 m/s", b"HF-27 correction 7.2 m/s"):
        content = b"BT /F1 14 Tf 24 630 Td ("+phrase+b") Tj ET\n"
        parts.append(b"<< /Length %d >>\nstream\n" % len(content)+content+b"endstream")
    payload = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, part in enumerate(parts, 1):
        offsets.append(len(payload))
        payload.extend(b"%d 0 obj\n" % n + part + b"\nendobj\n")
    start, count = len(payload), len(parts)+1
    payload.extend(b"xref\n0 %d\n0000000000 65535 f \n" % count)
    for offset in offsets:
        payload.extend(b"%010d 00000 n \n" % offset)
    payload.extend(b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n" % (count, start))
    return bytes(payload)


class Converter(unittest.TestCase):
    @unittest.skipUnless(shutil.which("pdfinfo") and shutil.which("pdftotext"), "install Poppler")
    def test_physical_blank_and_last_page_are_preserved(self):
        data = sample()
        pages = extract(data, 1, 40)
        self.assertEqual(pages.total, 3)
        self.assertEqual([v.strip() for v in pages.text], [
            "HF-27 initial 6.5 m/s", "", "HF-27 correction 7.2 m/s",
        ])
        self.assertEqual(extract(data, 2, 2).text, pages.text[1:])
        self.assertEqual(extract(data, 3, 1).first, 3)
        with self.assertRaisesRegex(FetchError, "pdf_unreadable"):
            extract(b"%PDF-1.4\nmissing pages", 1, 2)

    @patch("wide_web_search.pdf_extract.shutil.which", return_value=None)
    def test_missing_optional_program(self, which):
        with self.assertRaisesRegex(FetchError, "poppler_unavailable"):
            extract(sample(), 1, 2)
        which.assert_called_once_with("pdfinfo")

    @patch("wide_web_search.pdf_extract._program", return_value=sys.executable)
    def test_input_output_and_timeout_bounds(self, program):
        payload = b"x" * 500_000
        self.assertEqual(_convert("test", [
            "-c", "import sys; print(len(sys.stdin.buffer.read()))",
        ], payload, size=20).strip(), b"500000")
        for code, reason, timeout in [
            ("import sys; sys.exit(3)", "pdf_copy_restricted", 5),
            ("import sys; sys.exit(1)", "pdf_unreadable", 5),
            ("print('x'*500000)", "pdf_text_limit", 5),
            ("import time; time.sleep(10)", "pdf_timeout", .1),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(FetchError, reason):
                _convert("test", ["-c", code], payload, size=128, timeout=timeout)

    @patch("wide_web_search.pdf_extract._program", return_value=sys.executable)
    def test_converter_scratch_files_do_not_land_in_the_search_folder(self, program):
        source = (
            "import json,os,pathlib\n"
            "cwd=pathlib.Path.cwd()\n"
            "path=cwd.parent.parent/'var'/'cache'/'fontconfig'\n"
            "path.mkdir(parents=True,exist_ok=True)\n"
            "(path/'generated').write_text('test')\n"
            "print(json.dumps([str(cwd),str(path),os.environ['TESSDATA_PREFIX']]))"
        )
        with patch.dict("os.environ", {"TESSDATA_PREFIX": "local-models"}):
            scratch, cache, models = json.loads(_convert("test", ["-c", source], b"", size=8192))
        self.assertNotEqual(Path(scratch), Path.cwd())
        self.assertFalse(Path(scratch).exists())
        self.assertFalse(Path(cache).exists())
        self.assertEqual(Path(models), Path.cwd() / "local-models")

    def test_failed_thread_start_releases_the_child_and_streams(self):
        spawn = subprocess.Popen
        children = []

        def start(*a, **kw):
            children.append(spawn(*a, **kw))
            return children[-1]

        with (
            patch("wide_web_search.pdf_extract._program", return_value=sys.executable),
            patch("subprocess.Popen", side_effect=start),
            patch("threading.Thread.start", side_effect=RuntimeError("thread unavailable")),
            self.assertRaisesRegex(FetchError, "pdf_converter_busy"),
        ):
            _convert("test", ["-c", "import sys; sys.stdin.read()"], b"x", size=8)
        self.assertIsNotNone(children[0].poll())
        self.assertTrue(children[0].stdin.closed)
        self.assertTrue(children[0].stdout.closed)
