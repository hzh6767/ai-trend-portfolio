"""Unicode folding can shift a match even if the total string length is unchanged."""

import unicodedata
import unittest

from wide_web_search.details import phrase
from wide_web_search.link_labels import match_labels
from wide_web_search.model import term_key
from wide_web_search.offsets import BLOCK, TextOffsets
from wide_web_search.pdf_extract import Pages
from wide_web_search.pdf_text import inspect_pages
from wide_web_search.reader import Article


class OffsetTests(unittest.TestCase):
    def test_matches_reference_prefix_lengths_across_boundaries(self):
        for text in (
            "aB" * 400,
            "观测站 温度 °C 2025年" * 76,
            "München Ⅰ ß ﬃ 東京 e\u0301 " * 23 + "ＥＮＤ",
            "a" * (BLOCK - 1) + "e\u0301ß" + "B" * BLOCK,
            "b" * (BLOCK - 1) + "\u1100\u1161\u11a8" + "ß" * BLOCK,
            "\u00a8ß OFFICE ㎏",
        ):
            with self.subTest(prefix=text[:35]):
                folded = term_key(text)
                offsets = TextOffsets(text, folded)
                raw = unicodedata.normalize("NFKC", text).casefold()
                trim = len(raw) - len(raw.lstrip())
                reference = [
                    max(0, min(len(folded), len(unicodedata.normalize("NFKC", text[:i]).casefold()) - trim))
                    for i in range(len(text)+1)
                ]
                self.assertEqual([offsets.normalized(i) for i in range(len(text)+1)], reference)
                inverse = {}
                for pos, size in enumerate(reference):
                    inverse[size] = pos
                for size, pos in inverse.items():
                    self.assertEqual(offsets.visible(size), pos)

    def test_length_changes_cancel_but_match_offset_still_moves(self):
        text = "ß " * 340 + "HF-27" + " e\u0301" * 340
        folded = term_key(text)
        self.assertEqual(len(text), len(folded))
        self.assertNotEqual(text.index("HF-27"), folded.index("hf-27"))
        offsets = TextOffsets(text, folded)
        self.assertEqual(offsets.visible(folded.index("hf-27")), text.index("HF-27"))
        info, quotes = inspect_pages(Pages(1, 1, (text,)), ["HF-27"])
        self.assertFalse(info["unquoted_occurrences"])
        self.assertIn("HF-27", quotes[0]["text"])
        start = quotes[0]["offset"]
        self.assertEqual(quotes[0]["text"], text[start:start+len(quotes[0]["text"])])
        label = match_labels([("title", text)], {"HF-27": phrase("HF-27")})
        self.assertIn("HF-27", label["title"])
        article = Article()
        article.feed("<p>"+text+"</p>")
        article.close()
        self.assertIn("HF-27", article.passages(["HF-27"])[0][2])
