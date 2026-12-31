"""Check reversible distinctions between subject evidence and search leads."""

import unittest
from copy import deepcopy

from tests.test_recovery import apply, article
from wide_web_search.focus import rerank
from wide_web_search.model import Settings


def rank(topic, rows, *terms, aliases=(), multiple=False):
    cfg = Settings(topic, ("wikipedia",), aliases=aliases, languages=("zh", "en"))
    raw = deepcopy(rows)
    rerank(cfg, [topic, *terms, *aliases], rows, multiple=multiple)
    for old, new in zip(raw, rows, strict=True):
        for k in old.keys() - {"focus", "display_score"}:
            assert old[k] == new[k]
    replay = deepcopy(rows)
    rerank(cfg, [topic, *terms, *aliases], rows, multiple=multiple)
    assert rows == replay
    return [r["focus"] for r in rows]


class LeadEvidence(unittest.TestCase):
    def test_archive_and_shell_vs_numbered_record(self):
        rows = [
            article("水鸟 Archives - 第3页 共27页"),
            article("水鸟 – 所有相关主题内容 – 第6 页，共17 页"),
            article("查阅更多 - 水鸟", publisher="水鸟"),
            article("index.example/records/5"),
            article("水鸟 - 42 | 数据库", url="https://index.example/files/042.html"),
            article("水鸟栖息地变化 - 水鸟", publisher="水鸟"),
            article("水鸟的迁飞", via="https://library.example/", match_type="link_only"),
        ]
        labels = rank("水鸟", rows)
        for reason, label in zip(
            ["navigation", "navigation", "publisher_only", "metadata_title"], labels[:4], strict=True
        ):
            self.assertTrue(label["lead_only"])
            self.assertIn(reason, label["signals"])
            self.assertNotEqual(label["level"], "primary")
        self.assertFalse(any(f.get("lead_only") for f in labels[4:]))

    def test_imports_and_multiple_topics_never_hidden(self):
        rows = [
            article("library.example/123", kind="user_excerpt"),
            article("水鸟 Archives", pdf={"page": 2}),
            article("水鸟 Archives", website_for=["entity"]),
        ]
        self.assertFalse(any(f.get("lead_only") for f in rank("水鸟", rows)))
        mixed = rank("水鸟", [article("水鸟 Archives")], multiple=True)
        self.assertFalse(mixed[0].get("lead_only"))

    def test_prefix_requires_a_disjoint_reference_entry(self):
        canonical = article(
            "星光大学", snippet="星光大学又稱东城星光，创办于上个世纪，设有五个学院。",
            categories=["reference"],
        )
        rival = article(
            "西城星光大学", snippet="西城星光大学是西城区的独立大学，提供多种语言教学。",
            categories=["reference"],
        )
        news = article("西城星光大学新校区落成")
        comparison = article("星光大学与西城星光大学共同举办学术会议")
        self.assertFalse(rank("星光大学", [canonical, news])[1].get("lead_only"))
        labels = rank("星光大学", [canonical, rival, news, comparison])
        self.assertIn("alternate_name", labels[2]["signals"])
        self.assertTrue(labels[2]["lead_only"])
        self.assertFalse(labels[3].get("lead_only"))
        explicit = rank("星光大学", [canonical, rival, news], aliases=("西城星光大学",))
        self.assertFalse(explicit[-1].get("lead_only"))

    def test_partial_substrings_preserve_plural_and_compound_forms(self):
        labels = rank("蓝月", [
            article(t, match_type="partial")
            for t in ("Moonbeam novels", "Blue moons", "MoonCam field guide", "Supermoons")
        ], "Blue moon")
        self.assertIn("fragment_match", labels[0]["signals"])
        self.assertFalse(any(f.get("lead_only") for f in labels[1:]))

    def test_reordered_terms_require_a_witness_for_missing_component(self):
        seed = article("防治山地森林火灾，清理枯枝")
        independent = article("山地森林火灾预防与枯枝治理", host="other.example")
        pair = article("森林枯枝危害，山地巡查加强")
        reordered = article("森林遭遇火灾，山地救援展开")
        loose = article("山地森林观光")
        topic = "山地森林火灾"
        self.assertEqual(apply(topic, [seed, pair, loose]), 1)
        self.assertNotIn("recovered", pair["focus"])
        self.assertEqual(apply(topic, [seed, independent, pair, reordered, loose]), 3)
        self.assertNotIn("recovered", loose["focus"])
        self.assertIn("paired_terms", pair["focus"]["signals"])
        self.assertIn("paired_terms", reordered["focus"]["signals"])
