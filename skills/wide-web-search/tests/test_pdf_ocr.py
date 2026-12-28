"""Opt-in recognition, resuming physical pages and carrying the machine-read labels."""

import copy
import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_feeds import command
from tests.test_pdf_converter import sample
from tests.test_pdf_occurrences import spaced
from tests.test_pdfs import HOST, PDF, leads
from wide_web_search.combine import combine_documents
from wide_web_search.demo import demo
from wide_web_search.exchange import load
from wide_web_search.explore import PublisherPlan, preview_continuation
from wide_web_search.mcp import Session
from wide_web_search.mentions import mentions
from wide_web_search.pdf_extract import Pages, extract
from wide_web_search.pdf_index import items_page
from wide_web_search.pdf_ocr import _words, languages, recognize, require_ocr
from wide_web_search.pdfs import check_pdfs, local_pages, queue, visit_publishers
from wide_web_search.render import export, markdown
from wide_web_search.summary import page
from wide_web_search.transport import FetchError

BODY = b"%PDF-1.7\nfixture"
LANG = "chi_sim+eng"
TSV = b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


class Engine(unittest.TestCase):
    def test_language_selection(self):
        self.assertEqual(languages("eng+chi_tra+jpn"), ["eng", "chi_tra", "jpn"])
        for bad in ("eng+eng", "eng++deu", "eng+chi_sim+deu+ita", "osd", "eng/", "--help",
                    "", None, 1, [], "eng.traineddata", "eng x", "eng\n", "aaa_"+"A"*20):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "language"):
                languages(bad)

    def test_preflight_before_download(self):
        with (
            patch("wide_web_search.pdfs.require_poppler"),
            patch("wide_web_search.pdf_ocr._program"),
            patch("wide_web_search.pdf_ocr._convert", return_value=b"Languages\neng\nchi_tra\n"),
            patch("wide_web_search.pdfs.PublisherSession", side_effect=AssertionError),
            self.assertRaisesRegex(ValueError, "chi_sim"),
        ):
            check_pdfs(demo(), hosts=[HOST], url=PDF, ocr=LANG)
        with (
            patch("wide_web_search.pdf_ocr._program", side_effect=FetchError("poppler_unavailable")),
            self.assertRaisesRegex(ValueError, "pdftoppm"),
        ):
            require_ocr("eng")
        with self.assertRaisesRegex(ValueError, "--text"):
            local_pages(demo(), b"HF-27", PDF, text=True, ocr="eng")

    def test_confidence_column_separation_and_chinese(self):
        tsv = TSV + (
            "5\t1\t1\t1\t1\t1\t20\t0\t50\t30\t89.5\t海风\n"
            "5\t1\t1\t1\t1\t2\t73\t0\t30\t30\t59.1\t站\n"
            "5\t1\t1\t1\t1\t3\t110\t0\t28\t32\t60.0\t4\n"
            "5\t1\t1\t1\t1\t4\t400\t0\t75\t32\t88.1\t500\n"
            "5\t1\t1\t1\t2\t1\t110\t0\t28\t32\t91.0\t更正\n"
        ).encode()
        self.assertEqual(_words(tsv), ("海风站 4\t500\n更正", 5, 1))
        for bad in (b"", b"\xff", TSV+b"5\t", tsv.replace(b"89.5", b"nan")):
            with self.assertRaisesRegex(FetchError, "ocr_output_invalid"):
                _words(bad)
        self.assertEqual(_words(TSV), ("", 0, 0))
        amount = TSV + (
            b"5\t1\t1\t1\t1\t1\t439\t465\t111\t25\t96\t19.50\n"
            b"5\t1\t1\t1\t1\t2\t579\t472\t48\t18\t96\tmm\n"
        )
        self.assertEqual(_words(amount)[0], "19.50 mm")
        self.assertEqual(_words(amount.replace(b"mm", b"520"))[0], "19.50\t520")

    def test_uses_only_image_pages_and_fixed_arguments(self):
        calls = []

        def program(name, args, data, **opts):
            calls.append(name)
            if name == "pdftoppm":
                self.assertEqual(args[:5], ["-f", "4", "-l", "4", "-singlefile"])
                self.assertEqual(data, BODY)
                self.assertEqual(args[-1], "-")
                self.assertLess(opts["size"], 5_000_000)
                return b"P5\n1 1\n255\n\xff"
            self.assertEqual(args[:4], ["stdin", "stdout", "-l", LANG])
            self.assertTrue(data.startswith(b"P5"))
            self.assertLessEqual(opts["timeout"], 20)
            return TSV + b"5\t1\t1\t1\t1\t1\t10\t10\t15\t5\t90\tHF-27\n"

        with patch("wide_web_search.pdf_ocr._convert", side_effect=program):
            part, record = recognize(BODY, Pages(8, 3, ("native", "  ", "last")), LANG)
            self.assertEqual(part.text, ("native", "HF-27", "last"))
            self.assertEqual(record["pages"][0]["page"], 4)
            with self.assertRaisesRegex(ValueError, "limit"):
                recognize(BODY, Pages(9, 1, ("",)*9), LANG)
        self.assertEqual(calls, ["pdftoppm", "tesseract"])

    def test_honor_copy_restriction(self):
        with (
            patch("wide_web_search.pdfs.check_converter"),
            patch("wide_web_search.pdf_extract._convert", return_value=b"Pages: 1\nEncrypted: yes (copy:no)\n"),
            patch("wide_web_search.pdf_ocr._recognize", side_effect=AssertionError),
            self.assertRaisesRegex(ValueError, "copy_restricted"),
        ):
            local_pages(demo(), BODY, PDF, ocr=LANG)

    @unittest.skipUnless(all(shutil.which(p) for p in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract")),
                         "install local Poppler and Tesseract")
    def test_real_tools_preserve_native_text_and_empty_page(self):
        try:
            require_ocr("eng")
        except ValueError as exc:
            self.skipTest(str(exc))
        data = sample()
        part = extract(data, 1, 8)
        same, record = recognize(data, part, "eng")
        self.assertEqual(part, same)
        self.assertEqual(record["pages"], [{"page": 2, "edge": 1600, "status": "empty"}])


class Recognition(unittest.TestCase):
    def setUp(self):
        self.original = ["HF-27 log", "", "", "HF-27 end", "", ""]
        self.pictures = {2: "海风观测站 HF-27 风速 7.2 m/s", 3: "HF-99 2025-07-03",
                         5: "", 6: "HF-27 last correction"}
        self.terms = ["HF-27", "HF-99", "风速", "7.2 m/s"]
        self.invoked = []
        for name, side_effect in (
            ("pdfs.check_converter", None), ("pdfs.extract", self.native),
            ("pdf_ocr._recognize", self.scan),
        ):
            stub = patch("wide_web_search." + name, side_effect=side_effect)
            stub.start()
            self.addCleanup(stub.stop)

    def native(self, data, first, limit, *, text):
        self.assertFalse(text)
        return Pages(len(self.original), first, tuple(self.original[first-1:first-1+limit]))

    def scan(self, data, page_number, spec, edge):
        if edge == 1600:
            self.invoked.append((page_number, spec))
        value = self.pictures[page_number]
        if isinstance(value, Exception):
            raise value
        return value, len(value.split()), int(bool(value))

    def read(self, doc=None, **kwargs):
        kwargs.setdefault("terms", self.terms)
        kwargs.setdefault("ocr", LANG)
        return local_pages(doc or demo(), kwargs.pop("data", BODY), PDF, **kwargs)

    def test_mixed_physical_pages_keep_distinct_ocr_markers(self):
        doc = self.read()
        proof = doc.audit["pdf_reads"][0]
        self.assertEqual(proof["blank_pages"], [5])
        self.assertEqual(proof["matches"]["HF-27"], [1, 2, 4, 6])
        self.assertEqual(proof["sha256"], hashlib.sha256(BODY).hexdigest())
        self.assertEqual([p for p, _ in self.invoked], [2, 3, 5, 6])
        quotes = [h for h in doc.hits if h.get("pdf")]
        self.assertEqual([(h["page"], "ocr" in h["pdf"]) for h in quotes],
                         [(1, False), (2, True), (3, True), (4, False), (6, True)])
        scan = quotes[1]["pdf"]["ocr"]
        self.assertEqual(scan["languages"], LANG)
        self.assertEqual(scan["text_sha256"], proof["occurrences"]["风速"][0]["text_sha256"])
        item = items_page(doc, needs_ocr=True, has_ocr=True)["items"][0]
        self.assertEqual((item["ocr_attempts"], item["ocr_pages"], item["blank_examples"]), (4, 3, [5]))
        self.assertEqual(doc.audit["pdf_coverage"]["ocr_excerpts"], 3)
        self.assertIn("pdf_ocr_review", {g["code"] for g in doc.audit["gaps"]})
        self.assertIn("#page=2", markdown(doc))
        self.assertIn("OCR 识别", markdown(doc))

    def test_later_opt_in_resumes_blanks_only_and_stops_on_empty_images(self):
        plain = self.read(ocr=None)
        self.assertFalse(self.invoked)
        self.assertEqual(items_page(plain, has_ocr=True)["total"], 0)
        first = self.read(plain)
        self.assertEqual(self.invoked, [(2, LANG), (3, LANG)])
        self.assertEqual(items_page(first)["items"][0]["blank_examples"], [5, 6])
        second = self.read(first)
        self.assertEqual(self.invoked[-2:], [(5, LANG), (6, LANG)])
        self.assertEqual(items_page(second)["items"][0]["checked_pages"], 6)
        with self.assertRaisesRegex(ValueError, "already checked"):
            self.read(second)
        self.pictures[5] = "HF-27 alternate language model"
        third = self.read(second, ocr="eng")
        self.assertEqual(self.invoked[-1], (5, "eng"))
        self.assertEqual(items_page(third, needs_ocr=True)["total"], 0)
        self.assertEqual(items_page(third)["items"][0]["state"], "read")
        retry = self.read(third, first=5, pages=1)
        self.assertEqual(self.invoked[-1], (5, LANG))
        self.assertEqual(items_page(retry)["items"][0]["ocr_pages"], 4)

    def test_failed_image_does_not_drop_later_pages_or_loop(self):
        self.pictures[2] = FetchError("pdf_timeout")
        doc = self.read()
        proof = doc.audit["pdf_reads"][0]
        self.assertEqual(proof["ocr"]["pages"][0], {"page": 2, "edge": 1600, "status": "error", "reason": "pdf_timeout"})
        self.assertIn(6, proof["matches"]["HF-27"])
        self.assertIn("pdf_ocr_failed", {g["code"] for g in doc.audit["gaps"]})
        self.assertEqual(items_page(doc)["items"][0]["ocr_failed"], 1)
        with self.assertRaisesRegex(ValueError, "already checked"):
            self.read(doc)

    def test_slice_cap_and_new_edition(self):
        self.original = [""] * 17
        self.pictures = dict.fromkeys(range(1, 18), "HF-27")
        first = self.read(pages=40)
        self.assertEqual(items_page(first)["items"][0]["next_page"], 9)
        second = self.read(first)
        self.assertEqual(items_page(second)["items"][0]["next_page"], 17)
        self.assertEqual(self.invoked, [(n, LANG) for n in range(1, 17)])
        new = self.read(second, data=BODY + b"new edition")
        self.assertEqual(items_page(new)["items"][0]["checked_pages"], 8)
        self.assertEqual(items_page(new)["items"][0]["versions"], 2)
        self.assertEqual(self.invoked[-8:], self.invoked[:8])

    def test_recovery_reuses_language_and_compares_the_exact_recognized_page(self):
        self.original = [""]
        self.pictures = {1: spaced(1, 14)}
        opts = {"terms": ["HF-27"]}
        first = self.read(**opts)
        self.assertEqual(items_page(first)["items"][0]["missing_occurrences"], 6)
        for spec in (None, "eng"):
            with self.assertRaisesRegex(ValueError, "recover these OCR excerpts"):
                self.read(first, recover=8, ocr=spec, **opts)
        self.assertEqual(len(self.invoked), 1)
        recovered = self.read(copy.deepcopy(first), recover=8, **opts)
        self.assertEqual(items_page(recovered)["items"][0]["missing_occurrences"], 0)
        self.assertTrue(all(h["pdf"]["ocr"]["languages"] == LANG for h in recovered.hits if "pdf" in h))
        self.pictures[1] += " correction"
        with self.assertRaisesRegex(ValueError, "pdf_text_changed"):
            self.read(first, recover=8, **opts)

    def test_preview_and_publisher_queue_agree_with_actual_page_order(self):
        client = Mock(hosts={HOST}, stopped=set())
        client.get.return_value = BODY
        plain = visit_publishers(leads(), client, self.terms, 1, 12)
        self.assertFalse(queue(plain, [HOST], self.terms)[0])
        plan = PublisherPlan([HOST], self.terms, pdf_files=1, pdf_pages=40, pdf_ocr=LANG)
        with patch("wide_web_search.pdf_ocr._convert", side_effect=AssertionError):
            preview = preview_continuation(plain, plan)
        self.assertEqual(preview["pdf_preview"][0]["first_page"], 2)
        self.assertEqual(preview["publisher_plan"]["pdf_pages"], 8)
        self.assertEqual(preview["by_host"][0]["pdfs_left"], 1)
        self.assertFalse(queue(plain, [HOST], self.terms, ocr=LANG, stopped={HOST})[0])
        second = visit_publishers(plain, client, self.terms, 1, 12, ocr=LANG)
        self.assertEqual(second.audit["pdf_reads"][-1]["first_page"], 2)
        self.assertEqual(queue(second, [HOST], self.terms, ocr=LANG)[0][0]["first_page"], 5)
        last = visit_publishers(second, client, self.terms, 1, 12, ocr=LANG)
        self.assertFalse(queue(last, [HOST], self.terms, ocr=LANG)[0])
        self.assertEqual(client.get.call_count, 3)
        with self.assertRaisesRegex(ValueError, "requires --pdf-files"):
            PublisherPlan([HOST], self.terms, pdf_ocr="eng")

    def test_save_reload_combine_and_evidence_views(self):
        self.original = [""]
        self.pictures = {1: "HF-27 海风观测站 风速 7.2 m/s"}
        doc = self.read()
        combined = combine_documents([(demo(), None), (doc, None)])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            export(combined, path)
            result = load(path, require_manifest=True)
            self.assertIn("ocrNote", (path / "report.html").read_text(encoding="utf-8"))
        evidence = mentions(result, "7.2 m/s", scope="quote")["observations"][0]
        marker = evidence["pdf"]["ocr"]
        self.assertEqual(marker["languages"], LANG)
        self.assertEqual(evidence["page"], 1)
        self.assertEqual(evidence["pdf"]["ref"], "R2/P1")
        entry = page(result, match="7.2 m/s", detail="风速", batch="R2")["results"][0]
        for record in (entry, entry["evidence"], entry["matching_hit"]):
            self.assertEqual(record["pdf"]["ocr"], marker)
            self.assertEqual(record["page"], 1)
        session = Session()
        run = session.remember(result, 10)["run_id"]
        listing = session.invoke("search_pdf_items", {"run_id": run, "has_ocr": True})
        self.assertEqual(listing["total"], 1)
        self.assertEqual(session.invoke("search_pdf_items", {"run_id": run, "needs_ocr": True})["total"], 0)
        with self.assertRaises(ValueError):
            session.invoke("search_pdf_text", {"run_id": run, "url": PDF, "text": "x", "ocr": LANG})

    def test_cli_reads_local_bytes_without_exporting_local_names(self):
        with tempfile.TemporaryDirectory() as directory, patch("wide_web_search.reader.fetch", side_effect=AssertionError):
            root = Path(directory)
            original = root / "my-local-file.pdf"
            original.write_bytes(BODY)
            export(demo(), root / "input")
            status, summary = command("pdfs", root/"input", "--file", original, "--url", PDF,
                                      "--ocr", LANG, "--term", "HF-27", "--out", root/"output")
            self.assertEqual(status, 0)
            self.assertEqual(summary["pdf_coverage"]["ocr_excerpts"], 2)
            _, listing = command("pdf-items", root/"output", "--has-ocr", "--needs-ocr")
            self.assertEqual(listing["total"], 1)
            self.assertEqual(listing["items"][0]["ocr_pages"], 3)
            for path in (root/"output").iterdir():
                self.assertNotIn(original.name.encode(), path.read_bytes())

    def test_reject_inconsistent_labels_pages_character_counts_and_fingerprints(self):
        demo_doc = self.read()
        for label in ("count", "language", "duplicate", "fingerprint", "missing", "extra",
                      "truncated", "lost", "blank", "invalid", "order"):
            with self.subTest(label=label), tempfile.TemporaryDirectory() as folder:
                doc = copy.deepcopy(demo_doc)
                record = doc.audit["pdf_reads"][0]
                rows = record["ocr"]["pages"]
                quotes = [r["pdf"] for r in doc.hits if "pdf" in r]
                if label == "count":
                    rows[0]["low_confidence"] = -1
                elif label == "language":
                    record["ocr"]["languages"] = "z"
                elif label == "duplicate":
                    rows.append(rows[-1])
                elif label == "fingerprint":
                    rows[0]["text_sha256"] = quotes[1]["ocr"]["text_sha256"] = "a"*64
                elif label == "missing":
                    del quotes[1]["ocr"]
                elif label == "extra":
                    quotes[0]["ocr"] = quotes[1]["ocr"]
                elif label == "truncated":
                    rows[0]["characters"] = 1
                elif label == "lost":
                    del record["ocr"]
                elif label == "blank":
                    rows[2]["page"] = 4
                elif label == "invalid":
                    rows[2].update(status="error", reason="")
                else:
                    rows.reverse()
                export(doc, Path(folder))
                with self.assertRaisesRegex(ValueError, "OCR|language"):
                    load(Path(folder))

    def test_full_page_keeps_searchable_headers_and_discovers_image_body(self):
        self.original = ["HF-27 native title", "", "HF-27 report number"]
        self.pictures[1] = "HF-27 header and HF-99 scanned body"
        doc = self.read(ocr_all=True)
        direct, image = doc.audit["pdf_reads"]
        self.assertNotIn("ocr", direct)
        self.assertTrue(image["ocr"]["full_page"])
        self.assertEqual(direct["sha256"], image["sha256"])
        self.assertEqual(direct["matches"], {"HF-27": [1, 3]})
        self.assertEqual(image["matches"]["HF-99"], [1, 3])
        item = items_page(doc)["items"][0]
        self.assertEqual((item["checked_pages"], item["ocr_pages"], item["blank_pages"]), (3, 3, 0))
        self.assertIn(1, item["variant_pages"])
        self.assertIn("pdf_variants", {g["code"] for g in doc.audit["gaps"]})
        with self.assertRaisesRegex(ValueError, "already checked"):
            self.read(doc, ocr_all=True)
        self.assertEqual(self.invoked, [(p, LANG) for p in (1, 2, 3)])
        self.assertIn("整页 OCR", markdown(doc))

    def test_full_page_after_prior_native_and_blank_only_scans(self):
        self.original = ["HF-27 native", "", "HF-27 native"]
        self.pictures[1] = "HF-27 new image"
        base = self.read()
        self.assertEqual(self.invoked, [(2, LANG)])
        first = self.read(base, ocr_all=True)
        self.assertEqual(self.invoked[-1], (1, LANG))
        last = self.read(first, ocr_all=True)
        self.assertEqual(self.invoked, [(p, LANG) for p in (2, 1, 3)])
        self.assertEqual(len(last.audit["pdf_reads"]), 3)
        self.assertEqual(sum(1 for h in last.hits if h.get("pdf") and not h["pdf"].get("ocr")), 2)
        with self.assertRaisesRegex(ValueError, "already checked"):
            self.read(last, ocr_all=True)

    def test_native_text_survives_failed_full_page_reads(self):
        self.original = ["HF-27 native"]
        self.pictures[1] = FetchError("ocr_failed")
        doc = self.read(ocr_all=True)
        self.assertIn("HF-27", items_page(doc)["items"][0]["matched_terms"])
        self.assertEqual(doc.audit["pdf_reads"][1]["status"], "no_text")
        self.assertEqual(doc.audit["pdf_coverage"]["ocr_failed"], 1)
        self.assertEqual(items_page(doc, needs_ocr=True)["total"], 0)
        self.assertEqual(items_page(doc, has_ocr=True)["total"], 0)
        self.assertEqual(doc.hits[-1]["quote"], "HF-27 native")
        self.assertNotIn("ocr", doc.hits[-1]["pdf"])

    def test_full_page_resume_and_recovery_with_text_header_in_one_download(self):
        self.original = ["Series notebook"]
        self.pictures[1] = spaced(1, 12)
        client = Mock(hosts={HOST}, stopped=set())
        client.get.return_value = BODY
        plan = PublisherPlan([HOST], ["HF-27"], pdf_files=1, pdf_ocr=LANG, pdf_ocr_all=True)
        first = visit_publishers(leads(), client, ["HF-27"], 1, 12, ocr=LANG, ocr_all=True)
        self.assertTrue(preview_continuation(first, plan)["publisher_plan"]["pdf_ocr_all"])
        self.assertFalse(preview_continuation(first, plan)["pdf_preview"])
        self.assertEqual(client.get.call_count, 1)
        self.assertEqual(items_page(first)["items"][0]["missing_occurrences"], 4)
        again = visit_publishers(first, client, ["HF-27"], 1, 12, url=PDF, recover=8, ocr=LANG)
        self.assertEqual(items_page(again)["items"][0]["missing_occurrences"], 0)
        self.assertEqual(client.get.call_count, 2)
        self.assertTrue(again.hits[-1]["pdf"]["ocr"]["full_page"])

    def test_cli_dry_run_and_one_full_page_check(self):
        self.original = ["HF-27 searchable header"]
        self.pictures[1] = "HF-99 image"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sample.pdf"
            source.write_bytes(BODY)
            export(leads(), root / "input")
            with patch("wide_web_search.pdfs.check_converter", side_effect=AssertionError):
                _, plan = command("plan", "--from", root/"input", "--publisher", HOST, "--pdf-files", 1,
                                  "--pdf-ocr-all", LANG)
                self.assertTrue(plan["publisher_plan"]["pdf_ocr_all"])
                self.assertEqual(plan["publisher_plan"]["pdf_pages"], 8)
            status, summary = command("pdfs", root/"input", "--file", source, "--url", PDF,
                                      "--ocr-all", LANG, "--term", "HF-27", "--term", "HF-99",
                                      "--out", root/"output")
            self.assertEqual((status, summary["pdf_coverage"]["ocr_excerpts"]), (0, 1))
            self.assertEqual(summary["pdf_coverage"]["excerpts"], 2)
            result = load(root/"output", require_manifest=True)
            self.assertEqual(items_page(result)["items"][0]["matched_terms"], ["HF-27", "HF-99"])

    def test_two_sizes_recover_different_terms_without_counting_unchanged_terms_twice(self):
        self.original = ["", ""]
        versions = {1: ("HF-27 average 7.2 m/s", "HF-27 new HF-99 7.3 m/s"),
                    2: ("HF-27 once", "HF-27 once")}
        seen = []

        def engine(data, physical, model, edge):
            seen.append((physical, edge))
            return versions[physical][int(edge == 2200)], 5, 0

        with patch("wide_web_search.pdf_ocr._recognize", side_effect=engine):
            doc = self.read()
        self.assertEqual(seen, [(1, 1600), (2, 1600), (1, 2200), (2, 2200)])
        original, added = doc.audit["pdf_reads"]
        self.assertEqual(original["matches"], {"HF-27": [1, 2], "7.2 m/s": [1]})
        self.assertEqual(added["matches"], {"HF-99": [1]})
        self.assertEqual(added["ocr"]["compared_to"], original["key"])
        self.assertEqual(doc.audit["pdf_coverage"]["ocr_new_excerpts"], 1)
        self.assertIn("pdf_ocr_numbers", {g["code"] for g in doc.audit["gaps"]})
        self.assertEqual(items_page(doc)["items"][0]["ocr_number_pages"], [1])
        self.assertEqual(doc.hits[-1]["pdf"]["ocr"]["edge"], 2200)
        self.assertEqual(doc.hits[-1]["pdf"]["ocr"]["disagreement"], "numbers")
        self.assertIn("数字有差异", markdown(doc))
        self.assertEqual(items_page(doc)["items"][0]["matched_occurrences"], 4)
        combined = combine_documents([(demo(), None), (doc, None)])
        with tempfile.TemporaryDirectory() as directory:
            export(combined, Path(directory))
            again = load(Path(directory), require_manifest=True)
            self.assertEqual(items_page(again)["items"][0]["ocr_number_pages"], [1])

    def test_supplement_only_replays_the_higher_resolution_that_found_it(self):
        self.original = [""]
        rendered = []

        def engine(data, physical, spec, edge):
            rendered.append(edge)
            return (spaced(1, 13), 500, 1) if edge == 2200 else ("no matches", 2, 0)

        with patch("wide_web_search.pdf_ocr._recognize", side_effect=engine):
            first = self.read(terms=["HF-27"])
            self.assertEqual(items_page(first)["items"][0]["missing_occurrences"], 5)
            second = self.read(first, recover=8, terms=["HF-27"])
            self.assertEqual(rendered, [1600, 2200, 2200])
            self.assertFalse(items_page(second)["items"][0]["missing_occurrences"])
            self.assertTrue(all(h["pdf"]["ocr"]["edge"] == 2200 for h in second.hits if "pdf" in h))
            exact = self.read(first, terms=["HF-27"], first=1, occurrence=9)
            self.assertEqual(exact.hits[-1]["pdf"]["ocr"]["edge"], 2200)
            self.assertEqual(exact.hits[-1]["pdf"]["ordinals"]["HF-27"], [9, 9])

    def test_second_size_can_fill_an_empty_first_read_or_fail_without_hiding_a_match(self):
        self.original = ["", ""]
        responses = [("", 0, 0), ("HF-27", 1, 1), ("HF-99", 1, 0), FetchError("ocr_failed")]
        with patch("wide_web_search.pdf_ocr._recognize", side_effect=responses):
            doc = self.read()
        report = items_page(doc)["items"][0]
        self.assertEqual(report["ocr_failed"], 1)
        self.assertEqual(report["blank_pages"], 0)
        self.assertEqual(report["matched_terms"], ["HF-27", "HF-99"])
        self.assertEqual(report["ocr_pages"], 2)
        self.assertEqual(report["ocr_number_pages"], [])

    def test_comparison_must_reference_the_matching_page_receipt(self):
        self.original = [""]
        answers = [("HF-27", 1, 0), ("HF-99", 1, 0)]
        with patch("wide_web_search.pdf_ocr._recognize", side_effect=answers):
            original = self.read()
        for target, fields in ((0, {"crosschecked": [5]}), (1, {"compared_to": "missing"}),
                               (1, {"full_page": True}), (1, {"languages": "fra"})):
            with self.subTest(target=target, fields=fields), tempfile.TemporaryDirectory() as directory:
                result = copy.deepcopy(original)
                result.audit["pdf_reads"][target]["ocr"].update(fields)
                export(result, Path(directory))
                with self.assertRaisesRegex(ValueError, "OCR"):
                    load(Path(directory))

    def test_ocr_only_details_and_candidates_keep_their_origin(self):
        self.original = [""]
        self.pictures = {1: "海风观测站 风速 HF-27 更正 12.70 mm"}
        doc = self.read()
        terms = {row["text"]: row for row in doc.audit["details"]}
        self.assertEqual(terms["更正"]["ocr_only_urls"], 1)
        with_ocr = mentions(doc, "12.70 mm", ocr="only")
        self.assertEqual((with_ocr["total"], with_ocr["ocr_only_urls"]), (1, 1))
        self.assertEqual(mentions(doc, "12.70 mm", ocr="exclude")["total"], 0)
        candidates = {row["term"]: row for row in doc.audit["leads"]["items"]}
        self.assertTrue(candidates["HF-27"]["ocr_only"])
        with self.assertRaisesRegex(ValueError, "OCR"):
            mentions(doc, "12.70 mm", ocr="unknown")
        session = Session()
        run = session.remember(doc, 10)["run_id"]
        result = session.invoke("search_mentions", {"run_id": run, "term": "HF-27", "ocr": "exclude"})
        self.assertFalse(result["total"])
        with tempfile.TemporaryDirectory() as directory:
            export(doc, Path(directory))
            _, result = command("mentions", directory, "HF-27", "--ocr", "only")
            self.assertEqual(result["total"], 1)
            _, result = command("mentions", directory, "HF-27", "--ocr", "exclude")
            self.assertEqual(result["total"], 0)

    def test_original_and_ocr_for_one_url_remain_one_source(self):
        self.original = ["海风观测站 HF-27 更正"]
        self.pictures = {1: "海风观测站 HF-27 更正 12.70 mm"}
        doc = self.read(ocr_all=True)
        terms = {row["text"]: row for row in doc.audit["details"]}
        self.assertEqual(terms["更正"]["ocr_urls"], 1)
        self.assertEqual(terms["更正"]["ocr_only_urls"], 0)
        found = mentions(doc, "HF-27")
        self.assertEqual((found["total"], found["quoted_urls"], found["ocr_only_urls"]), (2, 1, 0))
        self.assertNotIn("ocr", found["observations"][0]["pdf"])
        self.assertEqual(mentions(doc, "HF-27", ocr="exclude")["total"], 1)
        self.assertEqual(mentions(doc, "HF-27", ocr="only")["total"], 1)
        card = next(r for r in doc.results if r["url"] == PDF)
        self.assertNotIn("ocr", card["pdf"])
        candidate = next(r for r in doc.audit["leads"]["items"] if r["term"] == "HF-27")
        self.assertFalse(candidate["ocr_only"])

    def test_restore_native_then_both_scales_on_a_page_with_repeated_terms(self):
        self.original = [spaced(1, 12)]
        seen = []

        def engine(data, physical, model, edge):
            seen.append(edge)
            return spaced(1, 15 if edge == 1600 else 19), 1000, 5

        with patch("wide_web_search.pdf_ocr._recognize", side_effect=engine):
            doc = self.read(terms=["HF-27"], ocr_all=True)
            self.assertEqual(items_page(doc)["items"][0]["missing_occurrences"], 22)
            for spec, left in ((None, 18), (LANG, 11), (LANG, 0)):
                doc = self.read(doc, recover=32, ocr=spec, terms=["HF-27"])
                item = items_page(doc)["items"][0]
                self.assertEqual(item["missing_occurrences"], left)
                self.assertEqual(item["variant_pages"], [1])
                if spec:
                    self.assertEqual(doc.hits[-1]["pdf"]["ocr"]["disagreement"], "numbers")
            self.assertEqual(seen, [1600, 2200, 1600, 2200])
            with self.assertRaisesRegex(ValueError, "no unquoted"):
                self.read(doc, recover=32, terms=["HF-27"])
