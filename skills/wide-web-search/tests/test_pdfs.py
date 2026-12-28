"""PDF discovery and page checks stay separate from HTML fetches and title evidence."""

import copy
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from tests.test_feeds import command
from tests.test_reader import RULES
from wide_web_search.combine import combine_documents
from wide_web_search.demo import demo, update_demo
from wide_web_search.details import phrase
from wide_web_search.exchange import load
from wide_web_search.explore import PublisherPlan, explore, preview_continuation
from wide_web_search.headlines import from_snapshots
from wide_web_search.mcp import Session
from wide_web_search.pdf_extract import MAX_FILE_BYTES, Pages, extract
from wide_web_search.pdf_index import address, items_page, progress
from wide_web_search.pdf_links import MAX_LINKS, attachments
from wide_web_search.pdf_text import MAX_EXCERPTS, MAX_PAGE_CHARS, inspect_pages
from wide_web_search.pdfs import check_pdfs, local_pages, queue
from wide_web_search.render import export
from wide_web_search.sitemaps import from_snapshots as maps
from wide_web_search.transport import FetchError, NoFollowHTML
from wide_web_search.urls import allowed_path, allowed_pdf

HOST = "bulletins.test"
HOME = f"https://{HOST}/"
PDF = HOME + "log.pdf"
TERMS = ["HF-27", "HF-99", "2025-07-03", "2.50 m"]
TEXT = "HF-27 monthly record\f\fCorrection HF-27 on July 3, 2025\fHF-99 appendix\fHF-27 at 2.50 m\f"
HTML = b'<a href="log.pdf#page=3">Harbour notice</a><a href="log.pdf#page=5">Harbour update</a>'


def leads():
    return from_snapshots(demo(), [(HOME, HTML)], terms=["Harbour"])


def augment(doc, text=TEXT, **options):
    options.setdefault("terms", TERMS)
    return local_pages(doc, text.encode(), PDF, text=True, **options)


class Extraction(unittest.TestCase):
    def test_page_boundaries_include_blanks(self):
        p = extract(TEXT.encode(), 1, 20, text=True)
        self.assertEqual(p.total, 5)
        self.assertEqual(p.text[1], "")
        result, quotes = inspect_pages(p, TERMS)
        self.assertEqual(result["blank_pages"], [2])
        self.assertEqual(result["matches"], {
            "HF-27": [1, 3, 5], "HF-99": [4], "2025-07-03": [3], "2.50 m": [5],
        })
        self.assertEqual([q["page"] for q in quotes], [1, 3, 4, 5])
        self.assertEqual(extract(b"\xef\xbb\xbffirst\f\f\f\n", 2, 4, text=True).text, ("", ""))
        self.assertFalse(inspect_pages(Pages(2, 1, ("HF-", "27")), TERMS)[1])

    @patch("wide_web_search.pdf_extract._convert")
    def test_converter_gets_bytes_and_exact_interval(self, convert):
        convert.side_effect = [b"Pages: 4\n", b"\fThird page\f"]
        raw = b"%PDF-1.7\nexample"
        p = extract(raw, 2, 2)
        self.assertEqual(p, Pages(4, 2, ("", "Third page")))
        info, text = convert.call_args_list
        self.assertEqual(info.args, ("pdfinfo", ["-"], raw))
        self.assertEqual(text.args[1][:4], ["-f", "2", "-l", "3"])
        self.assertEqual(text.args[1][-2:], ["-", "-"])
        self.assertEqual(text.args[2], raw)

    @patch("wide_web_search.pdf_extract._convert")
    def test_no_invented_page_numbers(self, convert):
        raw = b"%PDF-1.4"
        for info, reason in (
            (b"No count", "pdf_page_count"), (b"Pages: 0", "pdf_page_count"),
            (b"Pages: 2\nPages: 3", "pdf_page_count"),
            (b"Pages: 2\nEncrypted: yes (copy:no)", "pdf_copy_restricted"),
            (b"Pages: 100001", "pdf_page_limit"),
        ):
            convert.return_value = info
            with self.assertRaisesRegex(FetchError, reason):
                extract(raw, 1, 2)
        convert.side_effect = [b"Pages: 3\n", b"only one\f"]
        with self.assertRaisesRegex(FetchError, "page_count"):
            extract(raw, 1, 3)

    def test_file_and_text_limits(self):
        for payload, text, code in (
            (b"A"*(MAX_FILE_BYTES + 1), False, "pdf_file_limit"),
            (b"<html>", False, "pdf_signature"),
            (b"%PDF-1.7", True, "pdf_text_encoding"),
            (b"\0", True, "pdf_text_encoding"), (b"\xff", True, "pdf_text_encoding"),
        ):
            with self.assertRaisesRegex(FetchError, code):
                extract(payload, 1, 1, text=text)
        with self.assertRaisesRegex(FetchError, "out_of_range"):
            extract(b"one", 2, 1, text=True)
        for start, size in ((False, 10), (1, 0), (0, 1), (1, 41)):
            with self.assertRaises(ValueError):
                extract(b"one", start, size, text=True)

    def test_rare_last_page_wins_over_repeated_header(self):
        p = Pages(40, 1, ("Header",)*38 + ("Header HF-27", "Header HF-99"))
        result, quotes = inspect_pages(p, ["Header", "HF-27", "HF-99"])
        self.assertEqual(len(quotes), MAX_EXCERPTS)
        self.assertEqual([q["page"] for q in quotes][-2:], [39, 40])
        self.assertEqual(result["matches"]["Header"], list(range(1, 41)))
        self.assertFalse(result["unquoted_terms"])

    def test_trace_unquoted_terms_and_truncated_text(self):
        terms = [f"HF-{i}" for i in range(12)]
        p = Pages(1, 1, ((" · " * 170).join(terms) + " " + "x" * MAX_PAGE_CHARS,))
        result, quotes = inspect_pages(p, terms)
        self.assertEqual(result["shortened_pages"], [1])
        self.assertEqual(len(result["unquoted_terms"]) + len(quotes), len(terms))
        self.assertTrue(all(len(q["text"]) <= 300 for q in quotes))

    def test_offsets_cover_normalization_and_table_columns(self):
        text = "Straße " * 100 + " ＨＦ－２７ 记录\n1   935.3\n细节"
        result, quotes = inspect_pages(Pages(1, 1, (text,)), ["HF-27", "1935.3", "细节"])
        self.assertEqual(result["matches"], {"HF-27": [1], "细节": [1]})
        self.assertTrue(any("ＨＦ－２７" in q["text"] for q in quotes))


class Discovery(unittest.TestCase):
    def test_canonicalization_does_not_expand_the_html_reader(self):
        self.assertEqual(allowed_pdf(PDF+"?utm_source=x#page=4", {HOST}), PDF)
        self.assertFalse(allowed_path(PDF, {HOST}))
        self.assertFalse(allowed_pdf(PDF, {"other.test"}))
        self.assertEqual(address(HOME+"科技.PDF"), HOME+"%E7%A7%91%E6%8A%80.PDF")
        for bad in (PDF+"?edition=5", PDF+"?token=secret", PDF+".html",
                    "http://bulletins.test/x.pdf", "https://person@bulletins.test/file.pdf",
                    "https://localhost/a.pdf", "https://bulletins.test:8000/a.pdf"):
            self.assertFalse(address(bad), bad)

    def test_visible_body_only_with_document_base(self):
        data = attachments("""
        <a download href="info.pdf">Download</a><base href="/older/">
        <a href="info.pdf#page=5">Duplicate</a>
        <a hidden href="invisible.pdf">Unpublished</a>
        <a href="details.pdf" rel="nofollow">Do not follow</a>
        <nav><a href="n.pdf">Navigation</a></nav>
        <a href="secret.pdf?token=hidden">Query</a>
        <a href="https://other.test/elsewhere.pdf">Other</a>
        <a href="intro.PDF"><img alt="Appendix"></a>""", HOME)
        self.assertEqual(data["pdf_links"], [
            {"rank": 1, "title": "Download", "url": HOME+"older/info.pdf"},
            {"rank": 8, "title": "Appendix", "url": HOME+"older/intro.PDF"},
        ])
        self.assertNotIn("secret", json.dumps(data))
        for tag in ('<meta name="robots" content="nofollow">', '<input type="password">'):
            self.assertFalse(attachments(HTML.decode()+tag, HOME))

    def test_omitted_links_reported(self):
        raw = "".join(f'<a href="/{i}.pdf">File</a>' for i in range(MAX_LINKS+3))
        self.assertEqual(attachments(raw, HOME)["pdf_links_omitted"], 3)

    def test_relevant_last_link_survives_the_attachment_cap(self):
        raw = "".join(f'<a href="/{i}.pdf">Appendix</a>' for i in range(MAX_LINKS+3))
        raw += '<a href="/last.pdf">HF-27</a>'
        data = attachments(raw, HOME, {"HF-27": phrase("HF-27")}, generic=True)
        self.assertEqual(data["pdf_links_omitted"], 4)
        self.assertEqual(data["pdf_links"][-1]["url"], HOME+"last.pdf")
        self.assertEqual(len(data["pdf_links"]), MAX_LINKS)

    def test_legacy_link_logs_are_reindexed_as_leads_only(self):
        doc = leads()
        doc.audit["headlines"][0].pop("pdf_links", None)
        with tempfile.TemporaryDirectory() as directory:
            export(doc, Path(directory))
            restored = load(Path(directory))
        catalog = items_page(restored)
        self.assertEqual(catalog["total"], 1)
        item = catalog["items"][0]
        self.assertEqual([o["ref"] for o in item["origins"]], ["H1#1","H1#2"])
        self.assertEqual(item["state"], "pending")
        self.assertFalse(any(".pdf" in hit["url"] for hit in restored.hits))

    def test_landing_page_requires_label_or_filename(self):
        data = (b'<a href="/manual.pdf" download>Harbour specs</a>'
                b'<a href="/Harbour_Log.pdf">Read it</a><a href="/unrelated.pdf">About</a>')
        doc = from_snapshots(demo(), [(HOME, data)], terms=["Harbour"])
        self.assertEqual([x["url"] for x in items_page(doc)["items"]],
                         [HOME+"manual.pdf", HOME+"Harbour_Log.pdf"])

    def test_sitemap_pdf_matches_dont_count_as_html(self):
        doc = maps(demo(), [(HOME+"map.txt", PDF.encode())], terms=["log"])
        self.assertEqual(items_page(doc)["items"][0]["url"], PDF)
        self.assertEqual(doc.audit["sitemaps"][0]["urls"], 0)


class Receipts(unittest.TestCase):
    def test_full_walk_has_no_duplicates(self):
        doc = leads()
        for step, next_page in enumerate((3, 5, None), 1):
            doc = augment(doc, pages=2)
            item = items_page(doc)["items"][0]
            self.assertEqual(item["next_page"], next_page)
            self.assertEqual(item["checked_pages"], min(5, 2*step))
        self.assertEqual(item["state"], "needs_text")
        self.assertEqual(item["matched_terms"], TERMS)
        self.assertFalse(item["unquoted_terms"])
        self.assertEqual(item["versions"], 1)
        self.assertEqual([doc.hits[i-1]["page"] for i in item["hit_ids"]], [1, 3, 4, 5])
        with self.assertRaisesRegex(ValueError, "already checked"):
            augment(doc)

    def test_auto_continuation_stops_at_the_next_previously_read_slice(self):
        doc = augment(demo(), pages=2, first=3)
        doc = augment(doc, pages=5, terms=[t.lower() for t in TERMS[::-1]])
        self.assertEqual(doc.audit["pdf_reads"][-1]["last_page"], 2)
        doc = augment(doc)
        self.assertEqual(doc.audit["pdf_reads"][-1]["first_page"], 5)
        self.assertEqual(items_page(doc)["items"][0]["matched_terms"], TERMS)

    def test_bytes_and_terms_are_independent(self):
        doc = augment(demo(), pages=2)
        changed = augment(doc, text=TEXT+"new edition", pages=2)
        another = augment(changed, text=TEXT+"new edition", pages=1, terms=["Other"])
        item = items_page(another)["items"][0]
        self.assertEqual(item["checked_pages"], 1)
        self.assertEqual(item["versions"], 2)
        self.assertIn("pdf_versions", {g["code"] for g in another.audit["gaps"]})
        self.assertEqual(progress(another.audit["pdf_reads"], TERMS)["checked_pages"], 2)
        self.assertEqual(another.audit["pdf_reads"][1]["first_page"], 1)

    def test_checklist_matches_actual_quotes_only(self):
        doc = augment(leads(), terms=["2025-07-03"])
        item = items_page(doc)["items"][0]
        hit = doc.hits[item["hit_ids"][0]-1]
        self.assertEqual(hit["page"], 3)
        self.assertEqual(hit["pdf"]["method"], "local_text")
        self.assertTrue(hit["locator"].startswith("PDF page 3"))
        self.assertEqual(hit["title"], PDF)
        self.assertFalse(hit["published"])
        self.assertIn("2025-07-03", hit["detail_evidence"])
        self.assertEqual(hit["detail_evidence"]["2025-07-03"][0]["field"], "quote")

    def test_distinguish_no_match_and_no_text(self):
        missing = augment(demo(), text="Unrelated text")
        empty = augment(demo(), text="\f\f")
        self.assertEqual(items_page(missing)["items"][0]["state"], "no_match")
        self.assertEqual(items_page(empty)["items"][0]["state"], "needs_text")
        self.assertIn("pdf_text", {g["code"] for g in empty.audit["gaps"]})
        self.assertEqual(len(missing.hits), len(demo().hits))
        self.assertFalse(queue(missing, [HOST], TERMS)[0])

    def test_combine_reindexes_page_links_and_preserves_each_batch(self):
        a = augment(leads(), pages=2)
        b = augment(update_demo(), first=3, pages=3)
        combined = combine_documents([(a, None), (b, None)])
        item = items_page(combined)["items"][0]
        self.assertEqual(item["reads"], ["R1/P1", "R2/P1"])
        self.assertEqual(item["checked_pages"], 5)
        self.assertTrue(all(combined.hits[i-1]["pdf"]["ref"] in item["reads"] for i in item["hit_ids"]))
        extended = augment(combined, terms=["Correction"])
        self.assertEqual(extended.audit["pdf_reads"][-1]["ref"], "R3/P1")
        self.assertEqual(extended.hits[-1]["batch"], "R3")

    def test_invalid_page_and_receipt_pairs_are_rejected(self):
        doc = augment(demo())
        for mutate in (
            lambda d: d.hits[-1].update(page=4),
            lambda d: d.hits[-1]["pdf"].update(sha256="0"*64),
            lambda d: d.audit["pdf_reads"][0].update(excerpts=2),
            lambda d: d.audit["pdf_reads"][0].update(blank_pages=[5]),
            lambda d: d.audit.update(pdf_reads=[]),
        ):
            broken = copy.deepcopy(doc)
            mutate(broken)
            with tempfile.TemporaryDirectory() as directory:
                export(broken, Path(directory))
                with self.assertRaisesRegex(ValueError, "PDF"):
                    load(Path(directory))

    def test_offline_cli_no_process_or_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export(leads(), root/"in")
            text = root/"private-local-note.txt"
            text.write_text(TEXT, encoding="utf-8")
            with patch("wide_web_search.reader.fetch", side_effect=AssertionError), patch(
                "subprocess.Popen", side_effect=AssertionError
            ):
                code, info = command("pdfs", root/"in", "--url", PDF, "--text", text,
                                     "--term", "HF-99", "--out", root/"out")
                self.assertEqual(code, 0)
                self.assertEqual(info["pdf_coverage"]["excerpts"], 1)
                _, listing = command("pdf-items", root/"out")
                _, page = command("pdf-items", root/"out", "--id", listing["items"][0]["id"])
                self.assertEqual(page["pdf_reads"][0]["matches"], {"HF-99": [4]})
                _, hits = command("mentions", root/"out", "HF-99", "--scope", "quote")
                self.assertEqual(hits["total"], 1)
                _, verification = command("verify", root/"out")
                self.assertTrue(verification["ok"])
                self.assertNotIn(text.name,(root/"out"/"audit.json").read_text(encoding="utf-8"))

    def test_invalid_controls(self):
        doc = demo()
        for options in (
            {"hosts": [HOST], "url": "https://other.test/a.pdf"},
            {"hosts": [HOST], "url": PDF, "limit": 3},
            {"file": Path(__file__), "url": PDF, "hosts": [HOST]},
            {"first": 4}, {"limit": 0}, {"pages": 60}, {"hosts": ["localhost"]},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                check_pdfs(doc, **options)
        with self.assertRaisesRegex(ValueError, "unknown document"):
            items_page(doc, document="Dmissing")


class PublisherChecks(unittest.TestCase):
    def setUp(self):
        self.files = {
            HOME+"robots.txt": RULES,
            HOME: b'<a href="/report">Harbour report</a>',
            HOME+"report": b'<p>Harbour news</p><a download href="log.pdf">Appendix</a>',
            PDF: b"%PDF-1.7\nfixture",
        }
        self.requests = []
        for target, opts in (
            ("reader.fetch", {"side_effect": self.fetch}),
            ("reader.time.sleep", {}), ("reader.public_dns", {}),
            ("pdfs.check_converter", {}), ("pdfs.extract", {"side_effect": self.extract}),
        ):
            mock = patch("wide_web_search."+target, **opts)
            mock.start()
            self.addCleanup(mock.stop)

    def fetch(self, spec, _timeout, **kwargs):
        self.requests.append(spec.url)
        if spec.url == PDF:
            self.assertEqual(kwargs["types"], ("application/pdf",))
            self.assertEqual(kwargs["size"], MAX_FILE_BYTES)
        data = self.files[spec.url]
        if isinstance(data, Exception):
            raise data
        return data

    @staticmethod
    def extract(data, first, limit, **kwargs):
        return extract(TEXT.encode(), first, limit, text=True)

    def plan(self, count=1):
        return PublisherPlan((HOST,), ("Harbour", "HF-27", "HF-99"), map_files=0,
                             read_pages=1, pdf_files=count, pdf_pages=2)

    def test_pdf_opt_in_uses_one_paced_session_and_separate_term_receipts(self):
        doc = explore(demo(), self.plan())
        self.assertEqual(self.requests, [HOME+"robots.txt", HOME, HOME+"report", PDF])
        run = doc.audit["explorations"][-1]
        self.assertEqual(run["by_host"][0]["pdf_reads"], 1)
        self.assertEqual(run["by_host"][0]["pdf_excerpts"], 1)
        self.assertEqual(run["by_host"][0]["pages_with_excerpts"], 1)
        self.assertEqual([t["with_excerpt"] for t in run["term_checks"]], [1, 0, 0])
        self.assertEqual(run["by_host"][0]["next_step"], "continue")
        self.assertLessEqual(len(self.requests), run["plan"]["request_bound"])
        self.requests.clear()
        view = preview_continuation(doc, self.plan())
        self.assertEqual(view["pdf_preview"], [{"url": PDF, "first_page": 3}])
        self.assertFalse(self.requests)
        doc = explore(doc, self.plan())
        self.assertEqual(doc.audit["pdf_reads"][-1]["first_page"], 3)
        self.assertEqual(self.requests, [HOME+"robots.txt", PDF])
        doc = explore(doc, self.plan())
        self.assertFalse(preview_continuation(doc, self.plan())["pdf_preview"])
        self.assertEqual(doc.audit["explorations"][-1]["by_host"][0]["next_step"], "queue_empty")

    def test_later_pages_use_the_same_download_across_automatic_rounds(self):
        doc = explore(demo(), replace(self.plan(), rounds=8))
        self.assertEqual(self.requests, [HOME+"robots.txt", HOME, HOME+"report", PDF])
        log = doc.audit["explorations"]
        self.assertEqual([r["sequence"]["round_requests"] for r in log], [4, 0, 0])
        self.assertEqual([r["by_host"][0]["pdf_reused"] for r in log], [0, 1, 1])
        self.assertEqual([r["sequence"]["pdf_reused"] for r in log], [0, 1, 2])
        self.assertEqual(log[-1]["sequence"]["reason"], "queue_empty")
        records = doc.audit["pdf_reads"]
        self.assertEqual([r["first_page"] for r in records], [1, 3, 5])
        self.assertEqual([r["reused"] for r in records], [False, True, True])
        stamps = {hit["fetched_at"] for hit in doc.hits if hit["kind"] == "pdf_excerpt"}
        self.assertEqual(stamps, {records[0]["downloaded_at"]})
        with tempfile.TemporaryDirectory() as folder:
            export(doc, Path(folder))
            reread = load(Path(folder))
            self.assertEqual(doc.audit["pdf_reads"], reread.audit["pdf_reads"])
            for file in Path(folder).iterdir():
                self.assertNotIn(self.files[PDF], file.read_bytes())

    def test_pdf_memory_is_not_shared_with_a_new_invocation(self):
        result = explore(demo(), replace(self.plan(), rounds=2))
        self.assertEqual(self.requests.count(PDF), 1)
        self.files[PDF] += b"\nedition 2"
        done = explore(result, replace(self.plan(), rounds=8))
        self.assertEqual(self.requests.count(PDF), 2)
        logs = done.audit["pdf_reads"]
        self.assertEqual([x["first_page"] for x in logs], [1, 3, 1, 3, 5])
        self.assertNotEqual(logs[1]["sha256"], logs[2]["sha256"])
        self.assertFalse(logs[2]["reused"])

    def test_combined_pdf_term_links_reach_the_correct_passage_after_reindexing(self):
        source = explore(demo(), replace(self.plan(), rounds=6))
        first = source.audit["exploration_coverage"]
        self.assertEqual((first["with_excerpts"], first["with_any_excerpt"]), (1, 3))
        self.assertEqual((first["quoted_pdf_pages"], first["without_any_excerpt"]), (4, 0))
        terms = {r["term"]: r for r in first["terms"]}
        self.assertEqual(terms["HF-99"]["pdf"]["first_excerpt"]["page"], 4)
        self.assertEqual(terms["HF-27"]["pdf"]["quoted_pages"], 3)
        combined = combine_documents([(update_demo(), None), (source, None)])
        rolled = combined.audit["exploration_coverage"]
        self.assertEqual(rolled["quoted_pdf_pages"], 4)
        ref = next(r["pdf"]["first_excerpt"] for r in rolled["terms"] if r["term"] == "HF-99")
        self.assertEqual(ref["page"], 4)
        hit = combined.hits[ref["hit_id"]-1]
        self.assertIn("HF-99", hit["quote"])
        self.assertEqual(hit["batch"], "R2")
        with tempfile.TemporaryDirectory() as folder:
            export(combined, Path(folder))
            reread = load(Path(folder))
            self.assertEqual(reread.audit["exploration_coverage"], rolled)
            md = (Path(folder)/"report.md").read_text(encoding="utf-8")
            self.assertIn("PDF 摘录共 1 页", md)
            self.assertIn("最近一次连续补查", md)

    def test_reject_inconsistent_page_or_hit_in_a_saved_publisher_pass(self):
        from wide_web_search.publisher_history import refresh

        source = explore(demo(), replace(self.plan(), rounds=6))
        for change in [{"page": 2}, {"ocr": True}, {"result_id": "wrong"}, {"hit_id": 0}, {"hit_id": 1}]:
            with self.subTest(change=change):
                doc = copy.deepcopy(source)
                log = doc.audit["explorations"][0]
                term = next(c for c in log["term_checks"] if c["term"] == "HF-27")
                term["pdf"]["excerpts"][0].update(change)
                with self.assertRaisesRegex(ValueError, "publisher PDF"):
                    refresh(doc)

    def test_full_ocr_uses_one_download_for_three_readings(self):
        plan = PublisherPlan((HOST,), ("Harbour", "HF-27", "HF-99", "7.25 mm"), map_files=0,
                             read_pages=1, pdf_files=1, pdf_pages=2, pdf_ocr="chi_tra+eng", pdf_ocr_all=True)

        def image(data, number, spec, edge):
            self.assertEqual(spec, "chi_tra+eng")
            if number == 2:
                return "", 0, 0
            return ("HF-99 report" if edge == 1600 else "HF-99 report 7.25 mm"), 4, 0

        with patch("wide_web_search.pdf_ocr._recognize", side_effect=image):
            doc = explore(demo(), plan)
        self.assertEqual(self.requests, [HOME+"robots.txt", HOME, HOME+"report", PDF])
        self.assertEqual(len(doc.audit["pdf_reads"]), 3)
        run = doc.audit["explorations"][-1]
        self.assertEqual([t["with_excerpt"] for t in run["term_checks"]], [1, 0, 0, 0])
        self.assertEqual(run["by_host"][0]["pdf_reads"], 1)
        self.assertEqual(run["by_host"][0]["pdf_excerpts"], 3)
        self.assertLessEqual(len(self.requests), run["plan"]["request_bound"])
        with tempfile.TemporaryDirectory() as folder:
            export(doc, Path(folder))
            saved = load(Path(folder), require_manifest=True)
        self.assertEqual(preview_continuation(saved, plan)["pdf_preview"], [{"url": PDF, "first_page": 3}])

    def test_no_binary_download_by_default(self):
        doc = explore(demo(), self.plan(0))
        self.assertNotIn(PDF, self.requests)
        self.assertEqual(doc.audit["explorations"][0]["by_host"][0]["next_step"], "stage_disabled")
        self.assertEqual(items_page(doc)["items"][0]["state"], "pending")

    def test_nofollow_response_allows_text_without_attachment_discovery(self):
        self.files[HOME+"report"] = NoFollowHTML(self.files[HOME+"report"])
        doc = explore(demo(), self.plan())
        self.assertEqual(doc.audit["reads"][0]["status"], "read")
        self.assertEqual(items_page(doc)["total"], 0)
        self.assertNotIn(PDF, self.requests)

    def test_robots_exclusion_is_not_retried_by_automatic_continuation(self):
        self.files[HOME+"robots.txt"] = b"User-agent: *\nDisallow: /log.pdf\n"
        doc = explore(demo(), self.plan())
        self.assertEqual(doc.audit["pdf_reads"][0]["reason"], "robots_denied")
        self.assertNotIn(PDF, self.requests)
        self.assertEqual(preview_continuation(doc, self.plan())["pdf_errors_held"], 1)

    def test_stopped_host_survives_another_reader(self):
        self.files[PDF] = FetchError("rate_limited", stop=True, delay=42)
        doc = explore(demo(), self.plan())
        self.assertEqual(doc.audit["pdf_reads"][0]["retry_after_seconds"], 42)
        self.assertEqual(doc.audit["explorations"][0]["by_host"][0]["next_step"], "stopped")
        self.requests.clear()
        with self.assertRaisesRegex(ValueError, "stopped"):
            check_pdfs(doc, hosts=[HOST], url=PDF)
        self.assertFalse(self.requests)


class InMemory(unittest.TestCase):
    def test_text_tool_touches_no_file_process_or_network(self):
        session = Session()
        initial = session.remember(leads(), 1)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError), patch(
            "subprocess.Popen", side_effect=AssertionError
        ), patch("pathlib.Path.open", side_effect=AssertionError):
            opts = dict(run_id=initial["run_id"], text=TEXT, url=PDF, terms=TERMS)
            result = session.invoke("search_pdf_text", opts)
            page = session.invoke("search_pdf_items", {"run_id": result["run_id"]})
            item = page["items"][0]
            audit = session.invoke("search_pdf_items", {
                "run_id": result["run_id"], "document": item["id"],
            })
            self.assertEqual(audit["pdf_reads"][0]["matches"]["HF-99"], [4])
            self.assertEqual(items_page(session.runs[initial["run_id"]])["items"][0]["state"], "pending")
            for edits in ({"file": "path.pdf"}, {"publisher": HOST}, {"url": "file:///tmp/test.pdf"},
                          {"text": "海"*22000}, {"pages": 100}):
                with self.assertRaises(ValueError):
                    session.invoke("search_pdf_text", {**opts, **edits})
