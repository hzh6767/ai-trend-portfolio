"""Detail surfacing must distinguish signs and precision, even across locales."""

import json
import unittest
from unittest.mock import patch

from wide_web_search.analysis import analyze
from wide_web_search.catalog import settings
from wide_web_search.details import marked, phrase, targets
from wide_web_search.engine import search
from wide_web_search.mentions import mentions
from wide_web_search.model import term_key
from wide_web_search.reader import Article


class Quantities(unittest.TestCase):
    def check(self, target, yes=(), no=()):
        pattern = phrase(target)
        for text in yes:
            with self.subTest(target=target, occurrence=text):
                self.assertTrue(pattern.search(term_key(text)))
        for text in no:
            with self.subTest(target=target, rejected=text):
                self.assertFalse(pattern.search(term_key(text)))

    def test_decimal_groups_work_in_both_directions(self):
        spellings = [
            "1935.3", "1,935.3", "1.935,3", "1 935,3", "1\u202f935,3",
            "1'935.3", "1’935,3", "1935,3", "１９３５．３",
        ]
        for target in spellings:
            self.check(target, spellings, [
                "-1935.3", "−1.935,3", "1935.30", "1.935,30", "1935.3%",
                "1 935,3 %", "0.1935.3", "1\t935.3", "a1935.3b", "1935.3.0",
            ])

    def test_boundaries_never_drop_a_sign_or_percent(self):
        self.check("12", ["12", "12 kg", "12, then"], [
            "−12", "-12", "- 12", "+12", "12%", "12 %", "12‰", "12,5", "12.5",
            "12 350", "12'350", "12,350", "5.12", "v12", "12a", "AB-12",
        ])
        self.check("-12.5%", ["−12,5 %", "- 12.5%", "-12.5% growth"], [
            "12.5%", "+12.5%", "−12,50 %", "-12.5", "−12.5‰",
        ])
        self.check("+5%", ["+5 %", "＋５％"], ["5%", "-5%", "15%"])
        self.check("935.3", ["935.3"], ["1 935.3", "1,935.3", "1.935,3"])
        self.check("234567.89", ["234 567,89"], ["1 234 567,89"])
        self.check("2024", ["1999 2024", "2024年", "2024-01-02"], ["12024", "2024.01"])

    def test_keep_ambiguous_separator_and_recorded_precision(self):
        self.check("1.234", ["1.234"], ["1,234", "1234", "1.2340"])
        self.check("1,234", ["1,234"], ["1.234", "1234"])
        self.check("1234", ["1234", "1 234", "1’234"], ["1,234", "1.234"])
        self.check("1234567.80", ["1,234,567.80", "1.234.567,80", "1 234 567,80"], [
            "1234567.8", "1.234.567,801", "12 345 67,80",
        ])

    def test_keep_measurement_units_and_table_columns(self):
        self.check("12.5 kg", ["12,5kg", "12.5 kg"], ["12.5 g", "12.5kg/m", "-12.5kg"])
        self.check("12 m", ["12m", "12 m"], ["12mm", "12 mg", "12 m/s", "12 m2"])
        self.check("1935.3", ["1,935.3g", "1935,3克"], ["1935.3grams", "1935.3x"])
        self.check("1935.3克", ["1 935,3 克"], ["1935.3\t克", "1935.3千克"])
        self.check("2.5°C", ["2,5 ℃"], ["2.5°F", "-2.5 °C"])

    def test_extract_complete_amounts_without_splitting_dates_or_identifiers(self):
        text = 'Probe AB-12 2024年6月25日 "Flight 12" −12,5 % 1.935,3 g 5%'
        self.assertEqual(
            [x.text for x in targets(settings(text))[0]],
            ["AB-12", "2024年6月25日", "Flight 12", "−12,5 %", "1.935,3 g", "5%"],
        )
        self.assertEqual(marked("Probe 1")[1], [])

    def test_preserve_the_original_source_spelling_and_same_observation(self):
        rows = [
            {"title": "Probe A", "url": "https://example.org/samples", "story_text": s}
            for s in ("Mass 1.935,3 g", "Mass −1935.3 g", "Mass 1935.30 g", "Yield 1935.3%")
        ]
        cfg = settings("Probe", sources=["hn"], details=["1935.3 g"], budget=1, pages=1)
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            run = search(cfg, fetcher=lambda *_: json.dumps({"hits": rows, "nbPages": 1}).encode())
        doc = analyze(run)
        values = mentions(doc, "1935.3", also=["Probe"])
        self.assertEqual((values["total"], values["matched_urls"]), (1, 1))
        self.assertEqual(values["observations"][0]["fields"][0]["text"], "Mass 1.935,3 g")
        self.assertEqual(mentions(doc, "-1935,3 g")["total"], 1)
        self.assertEqual(mentions(doc, "1935.3%")["total"], 1)
        self.assertEqual(doc.audit["details"][0]["with_topic"], 1)

    def test_cross_locale_pairs_preserve_numeric_precision(self):
        for integer in (0, 1, 70, 326, 4921, 81049, 730820, 4587019, 63185229):
            for tail in ("1", "20", "5301", "00002"):
                for sign in ("", "-", "+"):
                    for unit in ("", "%", "kg", "°C", "克"):
                        target = f"{sign}{integer}.{tail}{unit}"
                        for grouping in (" ", ".", "’", "\u202f"):
                            text = f"{sign}{integer:,}".replace(",", grouping) + "," + tail
                            self.check(target, [text + unit], [text + "0" + unit])

    def test_reader_locates_the_original_not_the_normalized_length(self):
        page = Article()
        page.feed("<main><p>" + "前言" * 450 + "质量为１．９３５，３ 克。" + "结束" * 450 + "</p></main>")
        passages = page.passages(["1935.3克"])
        self.assertEqual(len(passages), 1)
        self.assertIn("１．９３５，３ 克", passages[0][2])
