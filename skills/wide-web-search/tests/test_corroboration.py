"""Similarity and conflict hints keep the evidence without certifying its truth."""

from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from tests import test_mentions
from tests.test_collections import sample
from wide_web_search import corroboration as check
from wide_web_search.model import Item

TITLE = "Station publishes its first seasonal wind survey"
EXCERPT = (
    "Station Alpha recorded a wind speed of 6.5 m/s. "
    "The crew will return to the harbour after completing their annual survey."
)


def result(number, *, snippet=EXCERPT, title=TITLE, **more):
    return dict(
        id=f"W{number}",
        host=f"site{number}.example",
        title=title,
        snippet=snippet,
        display_score=1 / number,
        **more,
    )


def record(row, *, hit=0, **values):
    return {
        "id": hit or int(row["id"][1:]),
        "result_id": row["id"],
        "title": row["title"],
        "snippet": row["snippet"],
        "source": "index",
        **values,
    }


class Corroboration(unittest.TestCase):
    def test_changed_units_and_polarity_stay_visible_despite_shared_text(self):
        text = EXCERPT + " The governor approved this change."
        rows = [
            result(1, snippet=text),
            result(2, snippet=text.replace("m/s", "km/h")),
            result(3, snippet=text.replace("approved", "rejected")),
        ]
        check.clusters(rows)
        self.assertFalse(any(r.get("content_group") for r in rows))

    def test_edited_copies_have_one_anchor_and_never_vote_for_each_other(self):
        rows = [
            result(2, title=TITLE + " — Desk", snippet=EXCERPT.replace("crew", "team")),
            result(1),
            result(3, title="Reprinted bulletin"),
        ]
        original = deepcopy(rows)
        check.clusters(rows)
        self.assertEqual(rows[0]["same_content_as"], "W1")
        self.assertEqual(rows[2]["same_content_as"], "W1")
        self.assertEqual(rows[1]["content_group"]["size"], 3)
        self.assertLess(rows[0]["display_score"], original[0]["display_score"])
        self.assertEqual(rows[1]["display_score"], original[1]["display_score"])
        first = deepcopy(rows)
        check.clusters(rows)
        self.assertEqual(rows, first)
        info = check.summarize(rows, [record(row) for row in rows])
        self.assertEqual(
            (info["groups"], info["cross_host_groups"], info["copies"], info["distinct"]),
            (1, 1, 2, 1),
        )
        self.assertEqual(info["cross_checks"], 0)
        self.assertEqual(info["checks"], [])

    def test_short_titles_unread_links_and_distinct_coverage_stay_separate(self):
        rows = [
            result(1),
            result(2, snippet="A completely different article about a historic event."),
            result(3, via="https://catalog.example/"),
            result(4, kind="outbound_link"),
            result(5, title="Daily news", snippet=""),
            result(6, title="Daily news", snippet=""),
        ]
        check.clusters(rows)
        self.assertFalse(any(r.get("content_group") for r in rows))
        info = check.summarize(
            rows, [record(row, via=row.get("via", ""), kind=row.get("kind", "")) for row in rows]
        )
        self.assertEqual([c["kind"] for c in info["checks"]], ["headline"])
        self.assertEqual(info["matching_values"], 0)

    def test_chinese_edited_copies_and_changed_number(self):
        text = "海风观测站实测近海风速为6.5米。研究人员今天公布了这份年度观测记录。"
        title = "海风观测站公布年度报告"
        rows = [
            result(1, title=title, snippet=text),
            result(2, title=title, snippet=text.replace("今天", "今日")),
            result(3, title=title, snippet=text.replace("6.5", "7.2")),
        ]
        check.clusters(rows)
        self.assertEqual(rows[1]["same_content_as"], "W1")
        self.assertNotIn("same_content_as", rows[2])
        hits = [record(r) for r in rows]
        original = deepcopy(hits)
        summary = check.summarize(rows, hits)
        self.assertEqual(hits, original)
        self.assertEqual(summary["conflicts"], 1)
        first = summary["checks"][0]
        self.assertEqual((first["kind"], first["scope"]), ("quantity", "cross_host"))
        self.assertEqual((first["left"]["value"], first["right"]["value"]), ("6.5米", "7.2米"))
        self.assertEqual((first["left"]["hit_id"], first["right"]["hit_id"]), (1, 3))

    def test_same_url_cannot_be_independent_and_updated_date_is_not_publication(self):
        rows = [result(1)]
        hits = [
            record(rows[0], hit=i, source=str(i), published=day, date_kind=kind)
            for i, (day, kind) in enumerate(
                [
                    ("2026-01-21", "published"),
                    ("2026-01-22", "updated"),
                    ("2026-01-23", "indexed"),
                    ("2026-01-24", "first_published"),
                    ("2026-01", "published"),
                    ("2026-01-25", "published"),
                ],
                1,
            )
        ]
        info = check.summarize(rows, hits)
        self.assertEqual(info["cross_checks"], 0)
        self.assertEqual(info["conflicts"], 1)
        (only,) = info["checks"]
        self.assertEqual(only["scope"], "same_url")
        self.assertEqual(only["kind"], "publication_date")
        self.assertEqual(only["right"]["hit_id"], 6)

    def test_only_aligned_values_units_dates_and_wording_are_compared(self):
        rows = [result(1, title="North", snippet=""), result(2, title="South", snippet="")]
        texts = [
            "The harbour permit was approved. The new jetty opens on 2026-01-03. Wind speed 15 m/s.",
            "The harbour permit was rejected. The new jetty opens on January 4, 2026. Wind speed 12 km/h.",
        ]
        hits = [record(row, quote=text) for row, text in zip(rows, texts, strict=True)]
        hits[1]["pdf"] = {"ocr": True}
        info = check.summarize(rows, hits)
        self.assertEqual(info["conflicts"], 2)
        self.assertEqual({c["kind"] for c in info["checks"]}, {"event_date", "wording"})
        self.assertTrue(all(c["right"]["ocr"] for c in info["checks"]))
        self.assertNotIn("harbour", json.dumps(info))

    def test_value_matches_prefer_differences_and_respect_shared_publishers(self):
        rows = [result(i, title=str(i), snippet="") for i in (1, 2, 3)]
        hits = [
            record(r, quote=f"Recorded pressure loss reached 7.2%. {r['title']}.") for r in rows
        ]
        self.assertEqual(check.summarize(rows, hits)["matching_values"], 1)
        hits[0]["publisher"] = hits[1]["publisher"] = "Research desk"
        self.assertEqual(check.summarize(rows, hits[:2])["cross_checks"], 0)
        hits[2]["quote"] = "Recorded pressure loss reached 7.5%."
        stats = check.summarize(rows, hits)
        self.assertEqual((stats["matching_values"], stats["conflicts"]), (0, 1))

    def test_maxima_and_content_free_audit(self):
        rows = [result(i, title=str(i), snippet="") for i in (1, 2)]
        hits = [
            record(
                r,
                quote=" ".join(f"Private station {i} reached {r['id'][1:]} kg." for i in range(17)),
            )
            for r in rows
        ]
        with patch.object(check, "MAX_CHECKS", 1):
            info = check.summarize(rows, hits)
        self.assertEqual(info["limited_hits"], 2)
        self.assertEqual(info["omitted"], check.MAX_FACTS - 1)
        self.assertEqual(len(info["checks"]), 1)
        self.assertNotIn("Private", json.dumps(info))

    @unittest.skipUnless(test_mentions.CHROME, "set CHROME_BIN to run the report checks")
    def test_browser_comparisons_and_optional_metrics(self):
        doc = sample(
            [
                Item(f"https://station{number}.example/", TITLE, snippet)
                for number, snippet in enumerate((EXCERPT, EXCERPT, EXCERPT.replace("6.5", "7.2")))
            ]
        )
        check.clusters(doc.results)
        doc.audit.update(
            corroboration=check.summarize(doc.results, doc.hits),
            routing={
                "recursive": {"attempts": 2, "new_urls": 3},
                "compensation": {"attempts": 1, "new_urls": 0},
            },
            history={"reused": 12, "new_urls": 5},
            semantic={"scored": 9},
        )
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id), one=s=>document.querySelector(s);
    const check=(v,label)=>{if(!v)throw new Error(label);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const count=()=>document.querySelectorAll("#cards article").length;
    const pick=value=>{
      el("facet").value=value;
      el("facet").dispatchEvent(new Event("change"));
    };
    check(!el("corroboration").hidden && count()===3 && fits(),"all links");
    const metrics=el("extraMetrics").textContent;
    check(["递归 2","失败补查 1","复用 12","新增 5","覆盖 9"].every(s=>metrics.includes(s)),"audit");
    el("compareTotals").click();
    one("#comparisons summary").click();
    check(one("#comparisons .sides").textContent.includes("7.2 m/s") && fits(),"comparison");
    pick("representativeOnly");
    check(count()===2,"one per group");
    const copy=JSON.parse(el("data").textContent).results.find(x=>x.same_content_as);
    el("filter").value=copy.host;
    el("filter").dispatchEvent(new Event("input"));
    check(count()===1 && el("cards").textContent.includes(copy.id),"matching copy survives");
    el("filter").value="";
    el("filter").dispatchEvent(new Event("input"));
    pick("similarOnly");
    check(count()===2,"copies and original");
    el("lang").click();
    check(el("compareTotals").textContent.includes("Differences") && fits(),"english");
    check(el("extraMetrics").textContent.includes("Reused tasks 12"),"audit en");
    el("jobs").click();
    check(el("corroboration").hidden,"search log");
    done("Checks complete");
  } catch(e) { done("Report error "+e.message); }
})();
"""
        with tempfile.TemporaryDirectory() as tmp:
            self.root = Path(tmp)
            for width in (320, 1280):
                with self.subTest(width=width):
                    test_mentions.Mentions.exercise_report(self, doc, exercise, width)
