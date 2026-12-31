"""Literal Chinese titles, operator preservation and bounded provider metadata."""

import unittest
from urllib.parse import parse_qs, urlsplit

from wide_web_search.endpoints import request_for
from wide_web_search.model import Question, Task
from wide_web_search.parsers import parse_item


def params(source, text="风力发电", angle="base", lang="zh"):
    job = Task(source, Question(text, lang, angle), 1, 8)
    return parse_qs(urlsplit(request_for(job, ("zh", "en")).url).query)


class ChineseMetadata(unittest.TestCase):
    def test_basic_and_variant_title_requests(self):
        for angle in ("base", "alias", "translation", "script_variant", "recursive"):
            with self.subTest(angle=angle):
                self.assertEqual(params("google-news", "風力發電", angle)["q"], ['intitle:"風力發電"'])
        self.assertEqual(params("kocpc")["search_columns[]"], ["post_title"])
        self.assertEqual(params("crossref")["query.title"], ["风力发电"])
        self.assertIn("abstract", params("crossref")["select"][0])
        for source in ("wiktionary", "wikinews", "wikiquote"):
            self.assertEqual(params(source)["srsearch"], ['"风力发电"'])

    def test_operator_questions_and_other_languages_keep_their_scope(self):
        for term in ("风力发电 site:example.com", '"太阳能"', "如何申请补贴", "新能源有哪些",
                     "太阳能 OR 风能", "风电的优点是什么", "intitle:新能源"):
            self.assertEqual(params("google-news", term)["q"], [term])
            self.assertEqual(params("crossref", term)["query.bibliographic"], [term])
        self.assertEqual(params("google-news", "風力発電", lang="ja")["q"], ["風力発電"])
        self.assertEqual(params("google-news", "风电", angle="lead")["q"], ["风电"])
        self.assertEqual(params("google-news", '"风电"', angle="adaptive")["q"], ['"风电"'])

    def test_catalog_metadata_is_from_the_source_and_bounded(self):
        self.assertIn("subject", params("archive")["fl[]"])
        self.assertIn("description", params("archive")["fl[]"])
        row = dict(identifier="v1", title="Proceedings",
                   subject=["<i>风力发电</i>", "能源"], description=["<p>技术研究</p>"])
        self.assertEqual(parse_item("archive", row).snippet, "风力发电, 能源 · 技术研究")
        bare = dict(identifier="x", title="News", subject=[None, {}], description=123)
        self.assertEqual(parse_item("archive", bare).snippet, "")
        row.update(subject="s" * 1000, description="d" * 2000)
        self.assertLessEqual(len(parse_item("archive", row).snippet), 743)
        self.assertTrue(parse_item("archive", row).snippet.endswith("d" * 560))

    def test_paper_abstract_does_not_replace_title(self):
        row = dict(title=["Turbines"], abstract="<jats:p>Test &amp; verification</jats:p>",
                   DOI="10.1234/abc")
        hit = parse_item("crossref", row)
        self.assertEqual(hit.title, "Turbines")
        self.assertEqual(hit.snippet, "Test & verification")
        self.assertEqual(parse_item("crossref", dict(row, abstract={})).snippet, "")
