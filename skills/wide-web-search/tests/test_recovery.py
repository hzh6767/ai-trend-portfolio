"""Checks for local recovery of leads that the coarse topic classifier missed."""

import unittest
from copy import deepcopy

from wide_web_search.focus import rerank
from wide_web_search.model import Settings
from wide_web_search.recovery import recover


def article(title, host="daily.example", **fields):
    row = dict(
        title=title, snippet="", categories=["news"], publisher="", host=host,
        url=f"https://{host}/article", score=0.1, display_score=0.032,
        sources=["news"], website_for=[], matched=False,
        focus={"level": "other", "sense": "media", "signals": ["different_context"]},
    )
    return {**row, **fields}


def apply(topic, rows, *aliases):
    data = [
        dict(heading=True, index=False, compound=False, site=False, catalog=False, glossary=False)
        for _ in rows
    ]
    cfg = Settings(topic, ("google-news",))
    return recover(cfg, (topic, *aliases), rows, data, {"science"})


class Recovery(unittest.TestCase):
    def test_publishers_cannot_trigger_recovery(self):
        rows = [
            article("New sports record - Blue Lake News", publisher="Blue Lake News"),
            article("New sports record - Blue Lake", publisher="Blue Lake"),
            article("Blue-Lake pollution mapped in detail - North Gazette"),
            article("On blue lakeside trails"),
        ]
        self.assertEqual(apply("blue lake", rows), 1)
        self.assertEqual(rows[2]["focus"]["level"], "related")
        self.assertTrue(rows[2]["focus"]["recovered"])
        self.assertIn("topic_phrase", rows[2]["focus"]["signals"])
        self.assertEqual(rows[2]["score"], 0.1)
        self.assertGreater(rows[2]["display_score"], rows[0]["display_score"])
        self.assertEqual(apply("blue lake", rows), 0)

    def test_preserve_ambiguous_results_and_ignore_query_syntax(self):
        for signal in ("acronym", "ambiguous_translation", "navigation", "ambiguous_label"):
            row = article("Blue Lake changes after rainfall")
            row["focus"]["signals"].append(signal)
            self.assertEqual(apply("blue lake", [row]), 0)
        for query in ("-", "*", "A OR B", "site:example.com"):
            self.assertEqual(apply(query, [article("An unrelated headline - press")], "-"), 0)
        self.assertEqual(apply("orchid", [article("Lives without orchid")]), 0)

    def test_repeated_abbreviations_require_distinct_titles_and_outlets(self):
        first = article("首次展示彩色印刷工艺")
        second = article("彩色印刷原理综述")
        mirror = article(first["title"], host="mirror.example")
        self.assertEqual(apply("彩色印刷术", [first, second]), 0)
        self.assertEqual(apply("彩色印刷术", [first, mirror]), 0)
        second["publisher"] = "另一家报纸"
        self.assertEqual(apply("彩色印刷术", [first, second]), 2)
        self.assertIn("short_phrase", first["focus"]["signals"])

    def test_intervening_modifiers_and_translated_headlines(self):
        rows = [
            article("蓝鲸的最新生态研究成果"),
            article("蓝鲸游过海峡"),
            article("Blue whale research in new waters"),
            article("蓝鲸" + "海岸" * 20 + "研究"),
        ]
        self.assertEqual(apply("蓝鲸研究", rows, "blue whale research"), 2)
        self.assertIn("split_phrase", rows[0]["focus"]["signals"])
        self.assertIn("topic_phrase", rows[2]["focus"]["signals"])

    def test_short_subject_needs_three_hosts_and_cannot_seed_itself(self):
        anchors = [
            article("Orbit platform data", host=f"{i}.example", focus={
                "level": "primary", "sense": "science", "signals": ["title"],
            }) for i in range(3)
        ]
        candidate = article("Orbit has a new safety feature")
        self.assertEqual(apply("orbit platform", [*anchors[:2], candidate]), 0)
        self.assertEqual(apply("orbit platform", [*anchors, candidate]), 1)
        self.assertIn("supported_subject", candidate["focus"]["signals"])
        tags = article("One Two Orbit Three - Example")
        self.assertEqual(apply("orbit platform", [*anchors, tags]), 0)
        self.assertEqual(tags["focus"]["level"], "other")

    def test_end_to_end_counts_stable_and_original_class_retained(self):
        cfg = Settings("quantum model", ("google-news",))
        rows = [
            article(
                "Quantum model addresses a challenge - Daily",
                snippet="Journalism press tabloid magazine journalist broadcaster newspaper",
            ),
            article("Weekly entertainment", snippet="Newspaper film novel"),
        ]
        audit = rerank(cfg, [cfg.topic], rows)
        self.assertEqual(rows[0]["focus"]["level"], "related")
        self.assertIn("topic_phrase", rows[0]["focus"]["signals"])
        self.assertEqual(sum(audit["levels"].values()), 2)
        saved = deepcopy(rows)
        self.assertEqual(audit, rerank(cfg, [cfg.topic], rows))
        self.assertEqual(saved, rows)
