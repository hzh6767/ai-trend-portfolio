"""Check recorded mention coverage against the text in the actual PDF excerpts."""

import copy
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_feeds import command
from tests.test_pdfs import HOST, PDF, augment
from wide_web_search.demo import demo
from wide_web_search.exchange import load
from wide_web_search.mcp import Session
from wide_web_search.pdf_extract import Pages, extract
from wide_web_search.pdf_index import items_page
from wide_web_search.pdf_occurrences import occurrence_coverage
from wide_web_search.pdf_text import inspect_pages
from wide_web_search.pdfs import local_pages, visit_publishers
from wide_web_search.render import export


def spaced(pages=3, count=24):
    return "\f".join(
        "".join(f"HF-27 measurement {p} {i}. " + "x " * 180 for i in range(1, count+1))
        for p in range(1, pages+1)
    )


def captured(doc):
    return [
        tuple(map(int, pair)) for hit in doc.hits if hit["kind"] == "pdf_excerpt"
        for pair in re.findall(r"HF-27 measurement (\d+) (\d+)\.", hit["quote"])
    ]


def item(doc, term=""):
    return items_page(doc, matched_term=term)["items"][0]


def gaps(doc):
    return {row["code"] for row in doc.audit["gaps"]}


class Occurrences(unittest.TestCase):
    def test_late_correction_survives_same_page_header(self):
        raw = "HF-27 forecast 8 m. " + "filler " * 200 + "Correction HF-27 measured 2.50 m."
        report, quotes = inspect_pages(Pages(1, 1, (raw,)), ["HF-27"])
        self.assertEqual(len(quotes), 2)
        self.assertEqual([q["ordinals"]["HF-27"] for q in quotes], [[1, 1], [2, 2]])
        self.assertIn("Correction", quotes[1]["text"])
        row = report["occurrences"]["HF-27"][0]
        self.assertEqual(row["total"], 2)
        self.assertEqual(row["quoted"], [[1, 2]])
        self.assertFalse(report["unquoted_occurrences"])

    def test_edge_mentions_are_not_a_substitute_for_the_following_value(self):
        raw = "\f".join(["HF-27 "+"x "*143+"HF-27 7.2 m/s "+"f "*45]*8)
        doc = augment(demo(), text=raw, terms=["HF-27"])
        self.assertEqual(item(doc)["matched_occurrences"], 16)
        self.assertEqual(item(doc)["edge_occurrences"], 8)
        self.assertEqual(item(doc)["missing_occurrences"], 0)
        self.assertIn("pdf_edges", gaps(doc))
        self.assertEqual(items_page(doc, unquoted=True)["total"], 0)
        clipped = items_page(doc, needs_context=True, matched_term="HF-27")["items"][0]
        self.assertEqual([r["first_context_gap"] for r in clipped["term_pages"]], [2]*8)
        self.assertFalse(any("7.2" in h["quote"] for h in doc.hits if "pdf" in h))
        doc = augment(doc, text=raw, terms=["HF-27"], recover=8)
        self.assertFalse(item(doc)["edge_occurrences"])
        self.assertNotIn("pdf_edges", gaps(doc))
        self.assertEqual(items_page(doc, needs_context=True)["total"], 0)
        self.assertEqual(sum("7.2 m/s" in h["quote"] for h in doc.hits if "pdf" in h), 8)

    def test_one_more_pass_recovers_every_spaced_mention_once(self):
        raw = spaced()
        doc = augment(demo(), text=raw, terms=["HF-27", "other"])
        self.assertEqual(item(doc)["matched_occurrences"], 72)
        self.assertEqual(item(doc)["missing_occurrences"], 64)
        self.assertEqual(len(captured(doc)), 8)
        self.assertIn("pdf_occurrences", gaps(doc))
        with patch("wide_web_search.pdfs.extract", wraps=extract) as read:
            doc = local_pages(doc, raw.encode(), PDF, text=True, recover=64)
            read.assert_called_once_with(raw.encode(), 1, 3, text=True)
        data = item(doc, "hf-27")
        self.assertEqual([x["quoted"] for x in data["term_pages"]], [24]*3)
        self.assertFalse(data["missing_occurrences"])
        self.assertNotIn("pdf_occurrences", gaps(doc))
        self.assertEqual(data["terms"], ["HF-27", "other"])
        self.assertEqual(data["checked_pages"], 3)
        self.assertEqual(len(data["hit_ids"]), 72)
        self.assertEqual(sorted(captured(doc)), [(p, i) for p in range(1, 4) for i in range(1, 25)])
        with self.assertRaisesRegex(ValueError, "no unquoted"):
            local_pages(doc, raw.encode(), PDF, text=True, recover=1)
        with tempfile.TemporaryDirectory() as directory:
            export(doc, Path(directory))
            self.assertEqual(item(load(Path(directory)), "HF-27"), data)

    def test_focused_check_repeated_with_another_spelling_counts_once(self):
        raw = spaced(2, 18)
        doc = augment(demo(), text=raw, terms=["other", "HF-27"])
        todo = item(doc)["next_occurrence"]
        for spelling in ("hf-27", "ＨＦ－２７"):
            doc = augment(doc, text=raw, terms=[spelling], first=todo["page"],
                          occurrence=todo["ordinal"])
            self.assertEqual(captured(doc)[-1], (todo["page"], todo["ordinal"]))
            self.assertEqual(item(doc)["missing_occurrences"], 27)
            self.assertEqual(item(doc)["terms"], ["other", "HF-27"])
            self.assertEqual(item(doc)["checked_pages"], 2)
        with self.assertRaisesRegex(ValueError, "18 matches"):
            augment(doc, text=raw, terms=["HF-27"], first=1, occurrence=19)

    def test_unchecked_intervening_pages_stay_pending(self):
        raw = spaced(4, 11)
        doc = augment(demo(), text=raw, terms=["HF-27"], first=1, pages=1)
        doc = augment(doc, text=raw, terms=["hf-27"], first=4, pages=1)
        self.assertEqual(item(doc)["missing_occurrences"], 6)
        for pages, goal in ((2, 3), (4, 1), (4, 0)):
            doc = augment(doc, text=raw, terms=["HF-27"], recover=3 if goal != 1 else 2, pages=pages)
            self.assertEqual(item(doc)["next_page"], 2)
            self.assertEqual(item(doc)["checked_pages"], 2)
            self.assertEqual(item(doc)["missing_occurrences"], goal)
        self.assertEqual({page for page, _ in captured(doc)}, {1, 4})
        doc = augment(doc, text=raw, terms=["HF-27"])
        self.assertEqual(doc.audit["pdf_reads"][-1]["first_page"], 2)
        self.assertEqual(doc.audit["pdf_reads"][-1]["last_page"], 3)

    def test_term_selection_and_version_boundaries(self):
        raw = spaced(1, 13) + "\f" + spaced(1, 13).replace("HF-27", "HF-99")
        doc = augment(demo(), text=raw, terms=["HF-27", "HF-99"])
        doc = augment(doc, text=raw, terms=["hf-99"], recover=12)
        self.assertFalse(item(doc, "HF-99")["term_pages"][0]["missing"])
        self.assertFalse(items_page(doc, matched_term="HF-99", unquoted=True)["total"])
        self.assertEqual(items_page(doc, matched_term="HF-27", unquoted=True)["total"], 1)
        self.assertTrue(item(doc, "HF-27")["term_pages"][0]["missing"])
        with self.assertRaisesRegex(ValueError, "no unquoted"):
            augment(doc, text=raw, terms=["HF-99"], recover=12)
        with self.assertRaisesRegex(ValueError, "pdf_edition_changed"):
            augment(doc, text=raw+"revision", recover=12)
        updated = augment(doc, text=raw+"revision", terms=["HF-27"])
        by_edition = item(updated, "HF-27")["term_pages"]
        self.assertEqual(len(by_edition), 2)
        self.assertNotEqual(by_edition[0]["sha256"], by_edition[1]["sha256"])
        self.assertEqual(item(updated)["missing_occurrences"], 5)
        gaps = items_page(updated, matched_term="HF-27", unquoted=True)["items"][0]
        self.assertEqual([r["sha256"] for r in gaps["term_pages"]], [gaps["sha256"]])

    def test_date_dense_text_and_contiguous_ranges(self):
        paragraph = "2025年7月3日 2025-07-03 July 3, 2025 " * 150
        terms = ["2025-07-03"]
        doc = augment(demo(), text=paragraph, terms=terms)
        self.assertEqual(item(doc)["matched_occurrences"], 450)
        self.assertLessEqual(len(doc.audit["pdf_reads"][0]["occurrences"][terms[0]][0]["quoted"]), 8)
        for _ in range(4):
            if not item(doc)["missing_occurrences"]:
                break
            doc = augment(doc, text=paragraph, terms=terms, recover=24)
        self.assertEqual(item(doc)["missing_occurrences"], 0)
        self.assertEqual(item(doc, terms[0])["term_pages"][0]["quoted"], 450)

    def test_incompatible_arguments_rejected_before_extracting(self):
        doc = demo()
        with patch("wide_web_search.pdfs.extract", side_effect=AssertionError):
            for opts in (
                {"recover": True}, {"recover": 0}, {"recover": 65}, {"recover": 4, "first": 2},
                {"recover": 1, "occurrence": 4}, {"recover": 1}, {"occurrence": 4},
                {"occurrence": False, "first": 2}, {"occurrence": 2, "first": 1, "terms": ["x", "y"]},
            ):
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    augment(doc, **opts)

    def test_reject_inconsistent_ordinal_intervals_and_counts(self):
        doc = augment(demo(), text=spaced(1, 12), terms=["HF-27"])
        for changes in (
            {"total": 13}, {"quoted": [[1, 2], [2, 6]]}, {"quoted": [[0, 1]]},
            {"quoted": [[1, 13]]}, {"text_sha256": "short"},
        ):
            broken = copy.deepcopy(doc)
            broken.audit["pdf_reads"][0]["occurrences"]["HF-27"][0].update(changes)
            with tempfile.TemporaryDirectory() as directory:
                export(broken, Path(directory))
                with self.assertRaisesRegex(ValueError, "PDF"):
                    load(Path(directory))
        log = doc.audit["pdf_reads"][0]
        changed = copy.deepcopy(log)
        changed["occurrences"]["HF-27"][0].update(total=13)
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            occurrence_coverage([log, changed])

    def test_one_download_and_none_after_recovery(self):
        client = Mock(hosts={HOST}, stopped=set())
        client.get.return_value = b"%PDF-1.7\nfixture"
        original = spaced(2, 11)

        def run(doc, **opts):
            return visit_publishers(doc, client, ["HF-27"], 1, 12, url=PDF, **opts)

        with patch("wide_web_search.pdfs.extract") as read:
            read.return_value = extract(original.encode(), 1, 12, text=True)
            initial = run(demo())
            self.assertEqual(item(initial)["missing_occurrences"], 14)
            complete = run(initial, recover=16)
            self.assertEqual(len(captured(complete)), 22)
            self.assertEqual(client.get.call_count, 2)
            self.assertEqual(read.call_count, 2)
            with self.assertRaisesRegex(ValueError, "no unquoted"):
                run(complete, recover=64)
            self.assertEqual(client.get.call_count, 2)
            read.return_value = extract((original + " debris").encode(), 1, 12, text=True)
            changed = run(initial, recover=16)
            self.assertEqual(item(changed)["last_error"], "pdf_text_changed")
            self.assertEqual(len(captured(changed)), 8)
            client.get.return_value += b" changed edition"
            updated = run(initial, recover=16)
            self.assertEqual(item(updated)["last_error"], "pdf_edition_changed")
            self.assertEqual(read.call_count, 3)

    def test_cli_and_session_can_recover_without_a_local_program(self):
        raw = spaced(1, 15)
        doc = augment(demo(), text=raw, terms=["HF-27"])
        session = Session()
        initial = session.remember(doc, 1)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError), patch(
            "subprocess.Popen", side_effect=AssertionError
        ), tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export(doc, root/"in")
            path = root/"pages.txt"
            path.write_bytes(raw.encode())
            code, _ = command("pdfs", root/"in", "--text", path, "--url", PDF,
                              "--recover", "10", "--out", root/"out")
            self.assertEqual(code, 0)
            _, result = command("pdf-items", root/"out", "--matched-term", "HF-27")
            self.assertEqual(result["items"][0]["term_pages"][0]["quoted"], 15)
            with patch("pathlib.Path.open", side_effect=AssertionError):
                result = session.invoke("search_pdf_text", {
                    "run_id": initial["run_id"], "text": raw, "url": PDF, "recover": 10,
                })
                data = session.invoke("search_pdf_items", {
                    "run_id": result["run_id"], "matched_term": "HF-27",
                })
                self.assertEqual(data["items"][0]["term_pages"][0]["quoted"], 15)
                self.assertEqual(item(session.runs[initial["run_id"]])["missing_occurrences"], 7)
