"""Distinguish actual subject articles from portals, names and drifting translations."""

import unittest
from copy import deepcopy
from dataclasses import replace

from wide_web_search.focus import rerank
from wide_web_search.model import Settings


def record(title, snippet, path, **overrides):
    row = dict(
        title=title, snippet=snippet, url=f"https://example.org/{path}", host="example.org",
        sources=["index"], score=0.01, matched=True, website_for=[],
    )
    return {**row, **overrides}


def score(cfg, terms, rows):
    raw = [(x["url"], x["score"]) for x in rows]
    result = rerank(cfg, terms, rows)
    assert raw == [(x["url"], x["score"]) for x in rows]
    replay = deepcopy(rows)
    rerank(cfg, terms, replay)
    assert rows == replay
    return result


class SubjectRanking(unittest.TestCase):
    def test_portal_copy_and_breadcrumbs_are_not_subject_articles(self):
        cfg = Settings("海风", ("wikipedia",), languages=("zh",))
        shells = [
            record("海风 - 生活网", "生活网提供优质范文与百科。", "a"),
            record("海风-资料网", "海风", "b"),
            record("论坛 › 海风", "", "go/air"),
            record("海风专题", "", "?tags=23"),
            record("海风 -资料集", "", "e"),
            record("站点 | 海风工具导航", "欢迎光临工具导航", ""),
            record("海风 / 活动", "", "c"),
            record("海风 了解更多相关内容", "", "d"),
        ]
        article = record("海风 - 气象台", "气象台解读海风的形成。", "news")
        score(cfg, [cfg.topic], [*shells, article])
        for row in shells:
            self.assertIn("navigation", row["focus"]["signals"])
            self.assertLess(row["display_score"], article["display_score"])
        self.assertNotIn("navigation", article["focus"]["signals"])

    def test_marketing_and_article_copy_with_the_same_title(self):
        cfg = Settings("Solar energy", ("news",))
        title = "Solar Energy News - Morning Post"
        portal = record(title, "Join our community of editors and receive updates.", "articles")
        article = record(title, "Solar energy generation increased this year.", "news")
        official = record(title, portal["snippet"], "index", website_for=["entity"])
        score(cfg, [cfg.topic], [portal, article, official])
        self.assertIn("navigation", portal["focus"]["signals"])
        for row in [article, official]:
            self.assertNotIn("navigation", row["focus"]["signals"])

    def test_extended_corporate_names_do_not_override_requested_names(self):
        cfg = Settings("青竹", ("wikipedia",), languages=("zh",))
        different = record("南方青竹集团", "某设备公司", "a")
        original = record("青竹集团", "青竹集团是一家制造公司", "b")
        score(cfg, [cfg.topic], [different, original])
        self.assertIn("qualified_name", different["focus"]["signals"])
        self.assertIn("subject", original["focus"]["signals"])
        self.assertLess(different["display_score"], original["display_score"])
        company = replace(cfg, topic=different["title"])
        score(company, [company.topic], [different])
        self.assertIn("subject", different["focus"]["signals"])

    def test_competing_translations_do_not_seed_a_false_context(self):
        cfg = Settings("蓝月", ("wikipedia",), languages=("zh", "en"))
        article = record("蓝月的由来", "一种自然现象", "article")
        tags = record("每日新闻 | 蓝月 | 其他标签", "", "tags-news")
        normal = record("Blue moon", "A second full moon within a month.", "blue_moon")
        brand = record("Blue Moon", "A popular computer operating system and its software.",
                       "blue_Moon")
        digest = record("一周速览｜蓝月新应用；其他消息", "本期技术快报", "weekly")
        rows = [normal, brand, article, digest, tags]
        terms = [cfg.topic, "Blue moon"]
        audit = score(cfg, terms, rows)
        self.assertEqual(audit["contexts"], [])
        self.assertIn("ambiguous_translation", brand["focus"]["signals"])
        self.assertIn("digest", digest["focus"]["signals"])
        self.assertIn("secondary_tag", tags["focus"]["signals"])
        self.assertGreater(
            min(x["display_score"] for x in (normal, article)),
            max(x["display_score"] for x in (brand, digest)),
        )
        longer = record("Blue Moon Festival", "The festival celebrates a lunar event.", "festival")
        score(cfg, [*terms, longer["title"]], [normal, brand, longer])
        self.assertNotIn("ambiguous_translation", longer["focus"]["signals"])
        explicit = replace(cfg, aliases=("Blue Moon",))
        score(explicit, terms, rows)
        self.assertNotIn("ambiguous_translation", brand["focus"]["signals"])
        # An imported caption cannot establish a competing spelling.
        quoted = dict(brand, kind="user_excerpt")
        score(cfg, terms, [normal, quoted])
        self.assertNotIn("ambiguous_translation", normal["focus"]["signals"])
        # An alternative headline style on an unrelated site is not a collision.
        brand.update(host="other.example", url="https://other.example/product")
        score(cfg, terms, rows)
        self.assertNotIn("ambiguous_translation", brand["focus"]["signals"])

    def test_sentence_capitalization_alone_is_not_a_collision(self):
        cfg = Settings("海风", ("wikipedia",))
        forms = [record(t, "A familiar breeze on the coast.", str(i))
                 for i, t in enumerate(["Sea breeze", "sea breeze"])]
        score(cfg, [cfg.topic, "Sea breeze"], forms)
        self.assertTrue(all("ambiguous_translation" not in x["focus"]["signals"] for x in forms))
