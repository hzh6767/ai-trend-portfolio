"""Offline checks for short labels, competing interpretations and weak titles."""

import unittest
from copy import deepcopy

from wide_web_search.focus import rerank
from wide_web_search.model import Settings


def rank(topic, *examples):
    rows = []
    for index, (source, title, excerpt) in enumerate(examples):
        host = f"{source}.example"
        path = f"users/{title}" if source == "profile" else str(index)
        rows.append(dict(
            title=title, snippet=excerpt, url=f"https://{host}/{path}", host=host,
            sources=[source], score=0.01, matched=True, website_for=[],
        ))
    cfg = Settings(topic, ("wikipedia",))
    audit = rerank(cfg, [topic], rows)
    replay = deepcopy(rows)
    rerank(cfg, [topic], replay)
    assert rows == replay
    return audit, sorted(rows, key=lambda row: -row["display_score"])


class Precision(unittest.TestCase):
    def test_catalog_homonyms_do_not_seed_an_unrelated_class(self):
        audit, rows = rank(
            "Vesper",
            ("wikidata", "Vesper", "rock band"),
            ("wikidata", "Vesper", "a 1994 film"),
            ("wikipedia", "Vesper (planet)", "A distant planet studied with a new orbit model."),
            ("news", "Vesper satellite", "Astronomy research on the planet"),
        )
        self.assertEqual(audit["contexts"], ["science"])
        self.assertEqual(sum(audit["levels"].values()), 4)
        self.assertEqual(rows[0]["title"], "Vesper (planet)")
        self.assertEqual(rows[1]["title"], "Vesper satellite")
        self.assertTrue(all(row["score"] == 0.01 for row in rows))
        for row in rows[2:]:
            self.assertIn("ambiguous_label", row["focus"]["signals"])

    def test_empty_account_and_echoed_titles_do_not_outrank_a_subject_article(self):
        _, rows = rank(
            "Vesper",
            ("index", "Vesper", ""),
            ("mirror", "Vesper", "Vesper"),
            ("profile", "Vesper", "Profile of a user"),
            ("news", "The history of Vesper", "A detailed introduction"),
        )
        self.assertEqual(rows[0]["sources"], ["news"])
        self.assertIn("profile_path", rows[-1]["focus"]["signals"])
        self.assertEqual(len(rows), 4)

    def test_navigation_and_passing_mentions_are_retained_below_direct_evidence(self):
        _, rows = rank(
            "月环",
            ("wikipedia", "月环", "月环主要指：甲或乙"),
            ("collection", "月环.zip", "一组资料"),
            ("wiktionary", "远方", "举例：遥望月环"),
            ("news", "月环的形成", "月环的成因分析"),
        )
        self.assertEqual(rows[0]["title"], "月环的形成")
        self.assertEqual(len(rows), 4)
        nav = next(r for r in rows if r["title"] == "月环")
        self.assertIn("disambiguation", nav["focus"]["signals"])
        self.assertNotIn("subject", nav["focus"]["signals"])

    def test_prefixed_compounds_and_analogies_do_not_act_like_the_plain_term(self):
        _, rows = rank(
            "风铃",
            ("news", "“城市风铃”展览", "艺术周"),
            ("news", "以风铃为灵感的设计", "设计奖"),
            ("news", "风铃的历史", "民俗"),
        )
        self.assertEqual(rows[0]["title"], "风铃的历史")
