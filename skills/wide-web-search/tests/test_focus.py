"""Offline regression tests for semantic ranking, ambiguity and reversible filtering."""

import unittest
from copy import deepcopy

from wide_web_search.analysis import Research
from wide_web_search.focus import rerank
from wide_web_search.model import Settings
from wide_web_search.summary import page


def fixture(query="Orion", *items, aliases=(), language="en", multiple=False):
    cfg = Settings(query, ("wikipedia",), aliases=aliases, languages=(language,))
    rows = []
    for i, (title, text) in enumerate(items):
        host = f"host{i}.example"
        rows.append(
            dict(
                title=title,
                snippet=text,
                host=host,
                url=f"https://{host}/",
                sources=["wikipedia"],
                score=0.01,
                matched=any(t.casefold() in title.casefold() for t in [query, *aliases]),
                hits=[i + 1],
                id=f"W{i}",
                published="",
                date_kind="",
                publisher="",
                time_match="any",
                match_type="title",
                kind="search_result",
                via="",
                website_for=[],
                same_title_as="",
            )
        )
    audit = rerank(cfg, [query, *aliases], rows, multiple=multiple)
    return Research(
        {"focus": audit, "details": []}, [], sorted(rows, key=lambda r: -r["display_score"])
    )


class FocusTests(unittest.TestCase):
    def test_two_meanings_and_an_acronym(self):
        doc = fixture(
            "Orion",
            ("ORION: unrelated work", "an experiment on a neural dataset"),
            ("Orion", "a wild animal species"),
            ("Orion Inc.", "device manufacturer"),
        )
        self.assertEqual(doc.audit["focus"]["contexts"], ["business", "nature"])
        self.assertEqual(doc.audit["focus"]["intent"], "mixed")
        self.assertEqual(doc.results[-1]["focus"]["level"], "other")
        self.assertIn("acronym", doc.results[-1]["focus"]["signals"])
        self.assertEqual(page(doc, focus="recommended")["total"], 2)
        self.assertEqual(page(doc, focus="other")["results"][0]["id"], "W0")
        self.assertEqual(page(doc, focus="primary", sense="business")["results"][0]["id"], "W2")
        self.assertEqual(page(doc, focus="primary", limit=1)["next_offset"], 1)
        self.assertEqual(page(doc)["total"], 3)
        with self.assertRaises(ValueError):
            page(doc, sense="unregistered")
        with self.assertRaises(ValueError):
            page(doc, focus="unregistered")

    def test_qualified_name_in_two_scripts(self):
        for topic, target in (
            ("小米手机", "business"),
            ("小米营养", "nature"),
            ("小米電影", "culture"),
        ):
            doc = fixture(
                topic,
                ("小米新品", "电子产品"),
                ("小米粥", "食物营养"),
                ("小米", "短篇电影"),
                language="zh",
            )
            self.assertEqual(doc.audit["focus"]["intent"], target)
            self.assertEqual(doc.results[0]["focus"]["sense"], target)
            self.assertEqual(doc.results[0]["focus"]["level"], "primary")

    def test_run_specific_vocabulary_does_not_escape_a_run(self):
        fragment = ("Solaris guide", "heliodor solstice")
        anchor = ("Solaris", "programming language heliodor solstice")
        before = fixture("Solaris", fragment)
        learned = fixture("Solaris", anchor, fragment)
        self.assertEqual(learned.results[-1]["focus"]["sense"], "software")
        self.assertEqual(before.results, fixture("Solaris", fragment).results)
        self.assertEqual(before.audit["focus"]["intent"], "unknown")

    def test_substrings_are_not_exact_terms_and_original_scores_survive(self):
        doc = fixture(
            "Mercury", ("Mercury", "planet with a short orbit"), ("Mercuryville", "planet")
        )
        self.assertEqual(doc.results[1]["focus"]["level"], "related")
        self.assertNotIn("title", doc.results[1]["focus"]["signals"])
        self.assertTrue(all(r["score"] == 0.01 for r in doc.results))
        items = deepcopy(doc.results)
        rerank(Settings("Mercury", ("wikipedia",)), ["Mercury"], items)
        self.assertEqual(doc.results, items)

    def test_multiple_topics_and_explicit_names_are_not_forced_into_one_filter(self):
        doc = fixture(
            "Orion company",
            ("Orion", "brand"),
            ("Nova", "newspaper"),
            aliases=("Orion", "Nova"),
            multiple=True,
        )
        self.assertEqual(page(doc, focus="recommended")["total"], 2)
        self.assertEqual(doc.audit["focus"]["intent"], "mixed")

    def test_sparse_metadata_is_flagged(self):
        doc = fixture("Argo", ("Argo inc.", ""), ("Argo Inc.", "computer manufacturer"))
        self.assertIn("title_only", doc.results[-1]["focus"]["signals"])

    def test_navigation_and_unrelated_businesses_do_not_define_the_subject(self):
        doc = fixture(
            "晨星",
            ("晨星", "晨星可能指：晨星集团、晨星日报"),
            ("晨星集团", "智能手机制造商"),
            ("晨星花园酒店有限公司诉讼", "关联公司"),
            ("晨星日报", "新闻集团旗下的公司"),
            ("Orion", "Orion may refer to: a planet"),
            aliases=("Orion",),
            language="zh",
        )
        self.assertEqual(doc.audit["focus"]["contexts"], ["business"])
        self.assertEqual(doc.results[0]["title"], "晨星集团")
        self.assertEqual(page(doc, focus="primary")["total"], 1)
        self.assertEqual(page(doc, sense="general")["total"], 2)
        self.assertEqual(sum("qualified_name" in x["focus"]["signals"] for x in doc.results), 2)

    def test_only_repeated_distinctive_vocabulary_rescues_an_unmatched_title(self):
        rows = [
            ("Orion Inc.", "computer manufacturer"),
            ("Orion processor", "zenith nova"),
            ("Orion hardware", "zenith nova"),
            ("Orion devices", "zenith nova"),
        ]
        doc = fixture("Orion", *rows, ("Release", "zenith nova"), ("Other", "zenith"))
        for r in doc.results:
            if r["title"] in ("Release", "Other"):
                self.assertEqual("shared_context" in r["focus"]["signals"], r["title"] == "Release")

    def test_ambiguous_modifiers_do_not_hide_technical_or_research_results(self):
        doc = fixture(
            "Argo",
            ("Argo", "edible fruit"),
            ("Argo Inc.", "computer manufacturer"),
            ("Argo II series", "computer series by Argo"),
            ("Study of Argo", "A novel method of recognizing a plant"),
            ("Argo in print", "a novel by a fiction writer"),
        )
        self.assertEqual(page(doc, focus="other")["total"], 1)
        self.assertEqual(page(doc, focus="other")["results"][0]["title"], "Argo in print")

    def test_a_term_in_both_fields_needs_independent_host_support(self):
        rows = [
            ("Orion Inc.", "computer manufacturer"),
            ("Orion processor", "zenith"),
            ("Orion hardware", "zenith"),
            ("Orion devices", "zenith"),
        ]
        for group, expected in [(rows, "related"), (rows[:-1], "other")]:
            doc = fixture("Orion", *group, ("Zenith troubleshooting", "zenith"))
            self.assertEqual(doc.results[-1]["focus"]["level"], expected)
