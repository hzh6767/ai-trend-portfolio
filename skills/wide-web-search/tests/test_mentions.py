"""Field-level evidence, offline follow-up questions and real report controls."""

import html
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_collections import PRIMARY, SECONDARY, joined, sample
from tests.test_export import execute
from wide_web_search import render
from wide_web_search.demo import calendar_demo, demo, discovery_demo, feed_demo, update_demo
from wide_web_search.exchange import load, merge
from wide_web_search.mcp import Session
from wide_web_search.mentions import mentions
from wide_web_search.model import Item
from wide_web_search.storage import write_lines
from wide_web_search.summary import page

EXTRA = {
    "url": "https://example.org/wind?utm_campaign=manual",
    "title": "复查说明",
    "quote": "海风观测站更正，2024年7月3日的样本质量为1935.3克。",
    "locator": "Appendix B",
    "query": "unseen metadata",
    "publisher": "Extra publisher",
    "source": "manual",
}
CHROME = os.environ.get("CHROME_BIN") or (
    "google-chrome" if os.getenv("GITHUB_ACTIONS") and sys.platform == "linux" else None
)


class Mentions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "result"
        render.export(demo(), self.root / "start")
        write_lines(self.root / "extra.jsonl", [EXTRA])
        self.doc = merge(self.root / "start", [self.root / "extra.jsonl"])
        render.export(self.doc, self.run)

    def test_a_preferred_quote_does_not_hide_an_older_observation(self):
        doc = load(self.run)
        info = page(doc, detail="2025-07-03")
        self.assertEqual(info["total"], 2)
        wind = next(row for row in info["results"] if "example.org" in row["url"])
        self.assertEqual(wind["title"], "复查说明")
        proof = wind["evidence"]
        self.assertEqual(proof["source"], "duckduckgo")
        self.assertEqual(proof["field"], "snippet")
        self.assertEqual(proof["status"], "match")
        self.assertIn("2025年7月3日", proof["text"])
        self.assertEqual(doc.hits[proof["hit_id"] - 1]["snippet"], proof["text"])
        review = page(doc, match="manual", detail="2025-07-03")["results"][0]["evidence"]
        self.assertEqual(review["status"], "date_review")
        self.assertEqual(review["dates"], {"2024-07-03": "other_year"})
        self.assertEqual(review["locator"], "Appendix B")

    def test_post_hoc_query_and_field_scope_need_no_network(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            result = mentions(self.doc, "１９３５．３", scope="quote", also=["更正"])
        self.assertEqual(result["matched_urls"], 1)
        self.assertEqual(result["quoted_urls"], 1)
        row = result["observations"][0]
        self.assertEqual(row["also_in"], {"更正": ["quote"]})
        self.assertEqual(row["fields"][0]["text"], EXTRA["quote"])
        self.assertEqual(row["fields"][0]["locator"], EXTRA["locator"])
        self.assertEqual(mentions(self.doc, "1935.3", scope="title")["total"], 0)
        self.assertEqual(mentions(self.doc, "复查说明", scope="title")["total"], 1)
        self.assertEqual(mentions(self.doc, "1935.30")["total"], 0)

    def test_co_terms_cannot_come_from_a_different_observation_of_the_same_url(self):
        self.assertEqual(mentions(self.doc, "1935.3", also=["原始数据"])["total"], 0)
        self.assertEqual(mentions(self.doc, "1935.3", also=["复查说明"])["total"], 1)
        self.assertEqual(mentions(self.doc, "1935.3", scope="quote", also=["复查说明"])["total"], 0)
        self.assertEqual(page(self.doc, detail="更正", match="原始数据")["total"], 0)

    def test_metadata_and_unopened_links_are_not_evidence(self):
        for text in ["unseen metadata", "extra publisher", "Appendix B", "utm_campaign"]:
            self.assertEqual(mentions(self.doc, text)["total"], 0)
        self.doc.hits[-1]["via"] = "https://example.net/directory"
        self.assertEqual(mentions(self.doc, "1935.3")["total"], 0)

    def test_actual_occurrences_and_ambiguous_dates_paginate_without_loss(self):
        first = mentions(self.doc, "2025-07-03", limit=1)
        self.assertEqual((first["total"], first["urls"], first["matched_urls"]), (3, 2, 1))
        self.assertEqual(first["review_urls"], 2)
        self.assertEqual(first["observations"][0]["status"], "match")
        self.assertEqual(first["next_offset"], 1)
        tail = mentions(self.doc, "2025-07-03", limit=2, offset=first["next_offset"])
        self.assertIsNone(tail["next_offset"])
        rows = first["observations"] + tail["observations"]
        self.assertEqual(len({row["hit_id"] for row in rows}), 3)
        self.assertTrue(all(row["status"] == "date_review" for row in tail["observations"]))
        self.assertEqual(mentions(self.doc, "2025-07-03", dates="exact")["total"], 1)
        self.assertEqual(mentions(self.doc, "2025-07-03", offset=100)["observations"], [])

    def test_both_a_matching_and_a_different_year_in_the_same_passage(self):
        self.doc.hits[-1]["quote"] += "2025年7月3日又有更新。"
        info = mentions(self.doc, "2025-07-03", scope="quote")
        self.assertEqual((info["matched_urls"], info["review_urls"]), (1, 1))
        self.assertEqual(info["observations"][0]["fields"][0]["dates"], {
            "2025-07-03": "match", "2024-07-03": "other_year"
        })

    def test_cli_and_mcp_have_the_same_evidence(self):
        status, out, err = execute(
            "mentions", self.run, "1935.3", "--scope", "quote", "--also", "更正", "--json"
        )
        self.assertEqual((status, err), (0, ""))
        session = Session()
        session.runs["sample"] = self.doc
        args = {"run_id": "sample", "term": "1935.3", "scope": "quote", "also": ["更正"]}
        result = session.invoke("search_mentions", args)
        self.assertEqual(result.pop("run_id"), "sample")
        self.assertEqual(result, json.loads(out))
        status, out, _ = execute("mentions", self.run, "2025-07-03", "--top", "1")
        self.assertEqual(status, 0)
        self.assertIn("Continue with --offset 1", out)
        self.assertIn("2025年7月3日", out)
        with self.assertRaises(ValueError):
            session.invoke("search_mentions", {**args, "scope": "publisher"})

    def test_limits_reject_bad_inputs_before_scanning(self):
        for args in [
            {"scope": "url"}, {"limit": 0}, {"offset": -1}, {"dates": "guess"},
            {"also": ["term"] * 7}, {"also": ["  "]}, {"also": "text"},
        ]:
            with self.assertRaises(ValueError):
                mentions(self.doc, "wind", **args)
        for text in [" ", "x" * 121]:
            with self.assertRaises(ValueError):
                mentions(self.doc, text)
        self.assertEqual(execute("mentions", self.run, "wind", "--top", "101", "--json")[0], 2)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_report_in_chrome(self):
        # Exercise a fixture on the rendered page using the normal script hash.
        # Only this temporary report includes the checks below.
        exercise = r"""
(() => {
  try {
    const el = id => document.getElementById(id);
    const cards = () => [...el("cards").querySelectorAll("article")];
    const check = (value, name) => { if (!value) throw new Error(name); };
    const select = (id, text) => [...el(id).querySelectorAll("button")]
      .find(b => b.textContent.includes(text)).click();
    check(cards().length === 2, "initial results");
    check(el("unserved").textContent.includes("名称检索记录"), "per-term coverage");
    select("detailList", "2025-07-03");
    check(cards().length === 2, "review entries still available");
    const exact = cards().find(c => c.querySelector(".evidence")?.textContent.includes("2025年7月3日"));
    check(exact && exact.querySelector("h3").textContent.includes("年度记录"), "actual headline");
    select("sourceList", "external/manual");
    check(cards().length === 1, "source within detail");
    check(cards()[0].querySelector(".evidence").textContent.includes("Appendix B"), "locator");
    el("filter").value="原始数据";
    el("filter").dispatchEvent(new Event("input"));
    check(cards().length === 0, "avoid cross-record matches");
    el("reset").click();
    el("lang").click();
    select("detailList", "更正");
    check(cards().length === 1, "one correction");
    const proof = cards()[0].querySelector(".evidence");
    check(proof.textContent.includes("1935.3") && proof.textContent.includes("Passage"), "English passage");
    check(proof.querySelector("a").hostname === "example.org", "raw source link");
    el("jobs").click();
    check(cards().length > 0, "query log");
    el("results").click();
    check(cards().length === 2, "return from query log");
    el("leads").click();
    select("sourceList", "external/manual");
    el("facet").value="leadQuantity";
    el("facet").dispatchEvent(new Event("change"));
    check(cards().length === 1, "one imported amount");
    check(cards()[0].querySelector(".evidence").textContent.includes("Appendix B"), "lead provenance");
    cards()[0].querySelector(".leadActions button").click();
    check(cards().length === 1 && el("current").textContent.includes("1935.3克"), "filtered source hit");
    check(cards()[0].querySelector("h3").textContent.includes("复查说明"), "original title");
    document.body.textContent = "Checks complete";
  } catch (error) {
    document.body.textContent = "Report error " + error.message;
  }
})();
"""
        self.exercise_report(self.doc, exercise)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_followup_journey_in_chrome(self):
        exercise = r"""
(() => {
  try {
    const el = id => document.getElementById(id);
    const cards = () => Array.from(el("cards").querySelectorAll("article"));
    const check = (ok, name) => { if (!ok) throw new Error(name); };
    const select = value => {
      el("facet").value=value;
      el("facet").dispatchEvent(new Event("change"));
    };
    el("leads").click();
    check(!el("leadHelp").hidden && cards().length===4, "lead inventory");
    select("leadNew");
    check(cards().length===1, "not scheduled");
    select("leadPending");
    check(cards().length===1, "budget deferred the date");
    select("leadChecked");
    check(cards().length===2, "both lookups complete");
    el("lang").click();
    check(cards().length===2 && el("leads").textContent.includes("Discovered"), "language and state");
    const code=cards().find(x=>x.querySelector("h3").textContent==="HF-27");
    check(code.textContent.includes("4 URLs returned") && code.textContent.includes("1 new match"), "marginal yield");
    code.querySelectorAll(".leadActions button")[1].click();
    check(cards().length===1 && el("jobs").getAttribute("aria-pressed")==="true", "specific lookup");
    check(cards()[0].querySelector("h3").textContent.includes("HF-27"), "selected query");
    el("leads").click();
    select("leadQuantity");
    check(cards().length===1, "one normalized measurement");
    el("filter").value="6,5";
    el("filter").dispatchEvent(new Event("input"));
    check(cards()[0].querySelector(".evidence").textContent.includes("6,5 m/s"), "exact variant");
    el("filter").value="";
    el("filter").dispatchEvent(new Event("input"));
    cards()[0].querySelector(".leadActions button").click();
    check(cards().length===2 && el("current").textContent.includes("6.5m/s"), "both measurements");
    const proofs=cards().map(c=>c.querySelector(".evidence").textContent);
    check(proofs.some(t=>t.includes("6,5 m/s")) && proofs.some(t=>t.includes("6.5 m/s")), "source spellings");
    el("reset").click();
    check(cards().length===5 && el("leadHelp").hidden, "reset restores complete list");
    document.body.textContent="Checks complete";
  } catch (error) {
    document.body.textContent="Report error "+error.message;
  }
})();
"""
        self.exercise_report(discovery_demo(), exercise)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_collection_in_chrome(self):
        doc = joined(
            sample(PRIMARY, details=["First reading"]),
            sample(SECONDARY, details=["Corrected reading"]),
        )
        exercise = r"""
(() => {
  const done = text => { window.parent.document.body.textContent=text; };
  try {
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const el=id=>document.getElementById(id);
    const cards=()=>[...el("cards").querySelectorAll("article")];
    function select(id,value) {
      el(id).value=value;
      el(id).dispatchEvent(new Event("change"));
    }
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    check(window.innerWidth===EXPECTED_WIDTH,"viewport width");
    check(!el("timeline").hidden && el("runList").children.length===2,"two inputs");
    check(el("runTotals").textContent.includes("2 个网址多次出现"),"overlap count");
    check(cards().length===4 && fits(),"initial geometry");
    const updates=el("runList").querySelectorAll("[data-change=new_evidence]");
    check(updates[0].disabled && !updates[1].disabled,"first input cannot update earlier evidence");
    updates[1].click();
    check(cards().length===1 && el("batch").value==="R2" && el("change").value==="new_evidence","input-specific updates");
    const pair=cards()[0].querySelector(".pair");
    check(pair.parentElement.open && pair.children.length===2,"comparison open");
    check(pair.children[0].textContent.includes("6.5 m/s") && pair.children[1].textContent.includes("7.2 m/s"),"two values");
    check(pair.children[0].textContent.includes("R1 #1") && pair.children[1].textContent.includes("R2 #2"),"original reference numbers");
    check(cards()[0].querySelectorAll(".matchedInput").length===1,"one matching observation");
    el("lang").click();
    check(el("batch").value==="R2" && el("change").value==="new_evidence","translated filters retained");
    check(el("runTitle").textContent.includes("each input") && fits(),"translated geometry");
    el("detailList").children[0].click();
    check(!cards().length,"earlier detail cannot leak through the same URL");
    el("detailList").children[1].click();
    check(cards().length===1 && cards()[0].querySelector(".evidence").textContent.includes("R2 #2"),"detail origin");
    el("leads").click();
    check(cards().length===2 && cards().every(c=>c.querySelector(".evidence").textContent.includes("R2 #2")),"lead origin");
    el("jobs").click();
    check(el("change").hidden && !el("change").value && cards().length===1,"batch-scoped jobs");
    check(cards()[0].querySelector(".meta").textContent.includes("R2"),"job provenance");
    el("results").click();
    select("change","repeat");
    check(cards().length===1 && cards()[0].textContent.includes("Open in July"),"repeated observation");
    select("batch","R1");
    check(!cards().length,"no earlier input for repeats");
    select("change","new_url");
    check(cards().length===3 && fits(),"first-seen URL filter");
    el("reset").click();
    check(cards().length===4 && !el("change").value && !el("batch").value,"reset full collection");
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(doc, exercise.replace("EXPECTED_WIDTH", str(width)), width)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_actual_update_demo_compares_like_queries_before_incidental_mentions(self):
        doc = joined(discovery_demo(), update_demo())
        exercise = r"""
(() => {
  const done=text=>{window.parent.document.body.textContent=text;};
  try {
    document.querySelectorAll("#runList [data-change=new_evidence]")[1].click();
    const pair=document.querySelector("#cards .pair");
    const [a,b]=pair.children;
    if (!a.textContent.includes("6.5 m/s") || !b.textContent.includes("7.2 m/s")) {
      throw new Error("pair lost the first reading from the same query");
    }
    if (!a.textContent.includes("R1 #1") || !b.textContent.includes("R2 #1")) {
      throw new Error("wrong observation number");
    }
    const fields=()=>document.querySelector("#cards .changedFields").textContent;
    if (fields()!=="差异字段 · 摘要") throw new Error("unexpected changes "+fields());
    document.getElementById("lang").click();
    if (fields()!=="Changed fields · Snippet") throw new Error("field translation");
    if (document.documentElement.scrollWidth>document.documentElement.clientWidth+1) {
      throw new Error("mobile comparison overflows");
    }
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        self.exercise_report(doc, exercise, 320)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_long_observation_list_in_chrome(self):
        doc = sample([
            Item("https://example.org/repeat", "Station", f"Observation number {i}")
            for i in range(1, 54)
        ])
        exercise = r"""
(() => {
  const done = text => { window.parent.document.body.textContent=text; };
  try {
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const el=id=>document.getElementById(id);
    const entries=()=>Array.from(document.querySelectorAll("#cards .hit"),n=>Number(n.dataset.hitId));
    document.querySelector("article summary").click();
    const [back,next]=document.querySelectorAll(".observationPages button");
    check(back.disabled && !next.disabled,"first controls");
    check(entries().length===20 && entries()[0]===1,"initial window");
    const all=entries();
    next.click();
    check(!back.disabled && !next.disabled,"middle controls");
    all.push(...entries());
    next.click();
    check(entries().length===13 && next.disabled,"partial last window");
    all.push(...entries());
    check(all.length===53 && all.every((value,i)=>value===i+1),"complete and ordered");
    back.click();
    check(entries()[0]===21 && !next.disabled,"previous");
    el("filter").value="number 53";
    el("filter").dispatchEvent(new Event("input"));
    check(entries()[0]===53 && entries().length===20,"matching original moves to front");
    const filtered=entries();
    document.querySelector(".observationPages button:last-child").click();
    filtered.push(...entries());
    document.querySelector(".observationPages button:last-child").click();
    filtered.push(...entries());
    check(filtered.length===53 && new Set(filtered).size===53,"no lost or duplicated IDs");
    el("reset").click();
    check(entries()[0]===1 && document.documentElement.scrollWidth<=document.documentElement.clientWidth+1,"reset and fit");
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        self.exercise_report(doc, exercise, 320)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_calendar_in_chrome(self):
        doc = calendar_demo()
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id);
    const cards=()=>[...el("cards").querySelectorAll("article")];
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const change=(id,value)=>{
      el(id).value=value;
      el(id).dispatchEvent(new Event("change"));
    };
    check(!el("windows").hidden && cards().length===5 && fits(),"dated report");
    el("windows").click();
    check(cards().length===6 && !el("windowHelp").hidden && fits(),"calendar list");
    check(cards()[0].querySelector("button").disabled,"no links for the empty period");
    change("facet","spanOutside");
    check(cards().length===1 && cards()[0].textContent.includes("D5"),"outside date retained");
    el("reset").click();
    change("facet","spanEmpty");
    check(cards().length===2,"two empty windows");
    el("reset").click();
    cards()[2].querySelectorAll("button")[1].click();
    check(el("windowId").value==="D3" && el("windowChange").value==="new_url","selected interval");
    check(el("current").textContent.includes("2024-02-29"),"full date on phone");
    check(cards().length===1 && cards()[0].textContent.includes("7.2 m/s"),"leap day correction");
    change("publication","inside");
    el("lang").click();
    check(el("windowId").value==="D3" && el("publication").value==="inside","translated selection");
    check(el("windowChange").value==="new_url" && cards().length===1 && fits(),"translated date report");
    change("publication","unknown");
    check(!cards().length,"no invented date");
    el("reset").click();
    change("windowId","D6");
    change("publication","inside");
    check(!cards().length,"another observation has a publication date");
    change("publication","unknown");
    check(cards().length===1 && cards()[0].querySelector(".windowChip").textContent.includes("Submitted"),
          "a submission is not a publication");
    check(cards()[0].querySelector(".observations .hit").classList.contains("matchedInput"),
          "show the matching record first");
    change("windowChange","new_evidence");
    check(cards().length===1 && cards()[0].querySelector(".versions").open,"compare with broad search");
    check(cards()[0].querySelector(".changedFields").textContent.includes("Title"),"different title");
    check(cards()[0].querySelector(".versions").textContent.includes("HF-27") && fits(),"comparison fits");
    change("windowChange","repeat");
    check(!cards().length,"repeat on another window");
    el("windows").click();
    cards()[5].querySelectorAll("button")[3].click();
    check(el("windowChange").value==="new_evidence" && cards().length===1,"old URL with new title");
    el("windows").click();
    cards()[4].querySelectorAll("button")[2].click();
    check(el("windowId").value==="D5" && el("pubScope").hidden,"log scope");
    check(cards().length===1 && cards()[0].textContent.includes("2024-03-08"),"filtered log");
    el("results").click();
    check(cards().length===1 && cards()[0].textContent.includes("2024-04-01"),"review returned date");
    el("reset").click();
    check(!el("windowId").value && !el("windowChange").value && cards().length===5 && fits(),"reset");
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(doc, exercise, width)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_feed_entries_in_chrome(self):
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id);
    const cards=()=>[...el("cards").querySelectorAll("article")];
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const choose=(id,value)=>{
      el(id).value=value;
      el(id).dispatchEvent(new Event(id==="filter"?"input":"change"));
    };
    check(!el("feeds").hidden && cards().length===5 && fits(),"distinct original URLs");
    check(el("cards").textContent.includes("F1 #7"),"entry on representative");
    el("feeds").click();
    check(cards().length===11 && !el("feedHelp").hidden && fits(),"all examined entries");
    const counts=[...el("sourceList").querySelectorAll(".count")].map(x=>x.textContent);
    check(counts.join(",")==="11,10,1","numbers count entries, not URLs");
    el("sourceList").querySelectorAll("button")[2].click();
    check(cards().length===1 && cards()[0].textContent.includes("校准在七月"),"late feed text");
    el("reset").click();
    choose("facet","feed_unretained");
    check(cards().length===1 && cards()[0].dataset.feedRef==="F1 #4","missing URL");
    choose("facet","feed_preview");
    check(cards().length===1 && cards()[0].dataset.feedRef==="F2 #1","partial text");
    choose("facet","feed_related_only");
    check(cards().length===1 && !cards()[0].querySelector("button"),"recommendation only");
    check(cards()[0].querySelector(".evidence a").href==="https://example.org/wind","related link");
    el("reset").click();
    choose("filter","f1#1");
    check(cards().length===1 && cards()[0].dataset.feedRef==="F1 #1","exclude entry 10");
    choose("filter","F1 #2");
    cards()[0].querySelector("button").click();
    check(el("results").getAttribute("aria-pressed")==="true","results selected");
    check(el("filter").value==="F1 #2" && el("feedId").value==="F1","precise position");
    check(cards().length===1 && cards()[0].querySelector("h3").textContent==="海风观测站更正",
          "other version must not replace correction");
    const matched=cards()[0].querySelectorAll(".hit.matchedInput");
    check(matched.length===1 && matched[0].textContent.includes("7.2 m/s"),"exact observation");
    el("lang").click();
    check(el("filter").value==="F1 #2" && cards().length===1 && fits(),"language switch");
    el("reset").click();
    choose("feedChange","new_evidence");
    check(cards().length===1,"old URL, different evidence");
    choose("feedChange","new_url");
    check(cards().length===3,"new URLs");
    el("feeds").click();
    choose("feedId","F1");
    check(cards().length===2 && cards()[0].textContent.includes("Updated 2025-07-05"),"updated only");
    el("jobs").click();
    check(el("feedScope").hidden,"no accidental feed filter on jobs");
    el("results").click();
    check(!el("feedId").value && !el("feedChange").value && cards().length===5 && fits(),"clear");
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        doc = feed_demo()
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(doc, exercise, width)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_headlines_in_chrome(self):
        from tests.test_reader import RULES
        from wide_web_search.demo import headline_demo
        from wide_web_search.reader import read_pages

        render.export(headline_demo(), self.root / "publisher")
        with patch("wide_web_search.reader.public_dns"), patch("wide_web_search.reader.time.sleep"), patch(
            "wide_web_search.reader.fetch", side_effect=[RULES, "<p>海风观测站仪器编号 HF-27。</p>".encode()]
        ):
            doc = read_pages(self.root / "publisher", ["example.org"], headline="H1#10")
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id);
    const cards=()=>[...el("cards").querySelectorAll("article")];
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const choose=(id,value)=>{
      el(id).value=value;
      el(id).dispatchEvent(new Event(id==="filter"?"input":"change"));
    };
    const group=name=>el("publisherGroups").querySelector('[data-group="'+name+'"]');
    const headline=()=>cards()[0].dataset.headlineRef;
    check(!el("headlines").hidden && cards().length===6 && fits(),"all URLs");
    el("publisherTotals").click();
    check(el("publisherTotals").textContent.includes("2 → 6") && fits(),"combined counts");
    for (const [key,n] of Object.entries({additional:4,feed_only:2,headline_only:1,known:1,both:1})) {
      group(key).click();
      check(cards().length===n && group(key).getAttribute("aria-pressed")==="true",key);
    }
    choose("feedId","F2");
    check(cards().length===0,"intersect groups and feed");
    el("headlines").click();
    check(el("feedScope").hidden && el("publisherStats").hidden && el("dateScope").hidden,"no other controls");
    check(cards().length===7 && fits(),"all matching positions, including navigation");
    choose("labelTerm","风速");
    check(cards().length===2 && fits(),"secondary label counted once");
    el("reset").click();
    check(el("headlineTotals").textContent.includes("检查 8 个标签"),"checked count");
    el("headlineHelp").querySelector("summary").click();
    check(el("headlineLogs").textContent.includes("SHA-256") && fits(),"audit");
    check(el("headlineLogs").textContent.includes("限制读取 1"),"restricted link");
    el("headlineHelp").querySelector("summary").click();
    choose("filter","H1#1");
    check(cards().length===1 && headline()==="H1 #1" && !cards()[0].querySelector("button"),"exact navigation");
    choose("filter","h1 #10");
    check(cards().length===1 && headline()==="H1 #10","exact double digit position");
    check(cards()[0].querySelector("blockquote").textContent.includes("HF-27"),"saved passage");
    el("lang").click();
    check(cards().length===1 && cards()[0].textContent.includes("Image alternative") && fits(),"field");
    el("cards").querySelector(".headlineActions button").click();
    check(cards().length===1 && el("filter").value==="H1 #10" && fits(),"locate headline");
    check(el("cards").querySelectorAll(".hit.matchedInput").length===1,"one highlighted label");
    choose("filter","H1#1");
    check(!cards().length,"unretained position cannot select another hit");
    el("headlines").click();
    choose("facet","label_query");
    check(cards().length===1 && !cards()[0].querySelector("h3 a"),"query link withheld");
    choose("facet","label_candidate");
    check(cards().length===4,"duplicates remain separate");
    choose("facet","label_pending");
    check(cards().length===3,"unread links");
    el("sourceList").querySelectorAll("button")[2].click();
    check(cards().length===1 && headline()==="H2 #1" && fits(),"narrow by page");
    choose("facet","label_alt");
    choose("filter","测量曲线");
    check(cards().length===1 && cards()[0].querySelector(".secondaryLabel").textContent.includes("风速"),"alternate");
    el("reset").click();
    choose("facet","label_read");
    check(cards().length===1 && headline()==="H1 #10","read links");
    el("cards").querySelectorAll(".headlineActions button")[1].click();
    check(cards().length===1 && el("facet").value==="excerpt" && el("cards").textContent.includes("HF-27"),"passage");
    el("reset").click();
    check(cards().length===6 && !el("feedId").value && fits(),"clear");
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(doc, exercise, width)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_sitemaps_in_chrome(self):
        from tests.test_reader import RULES
        from wide_web_search.demo import sitemap_demo
        from wide_web_search.reader import read_pages

        render.export(sitemap_demo(), self.root / "publisher")
        with patch("wide_web_search.reader.public_dns"), patch("wide_web_search.reader.time.sleep"), patch(
            "wide_web_search.reader.fetch", side_effect=[RULES, "<p>海风观测站仪器编号 HF-27。</p>".encode()]
        ):
            doc = read_pages(self.root / "publisher", ["example.org"], sitemap="M1#10")
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id);
    const cards=()=>[...el("cards").querySelectorAll("article")];
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const choose=(id,value)=>{
      el(id).value=value;
      el(id).dispatchEvent(new Event(id==="filter"?"input":"change"));
    };
    const group=name=>el("publisherGroups").querySelector('[data-group="'+name+'"]');
    const position=()=>cards()[0].dataset.sitemapRef;
    check(!el("sitemaps").hidden && cards().length===9 && fits(),"all URLs");
    el("publisherTotals").click();
    check(el("publisherTotals").textContent.includes("2 → 9") && fits(),"combined counts");
    check(el("publisherProgress").textContent.includes("1 个有原文摘录"),"verified article count");
    for (const [key,n] of Object.entries({additional:7,sitemap_only:3,all_three:1,feed_sitemap:1,headline_sitemap:1})) {
      group(key).click();
      check(cards().length===n && group(key).getAttribute("aria-pressed")==="true",key);
    }
    el("sitemaps").click();
    check(el("feedScope").hidden && el("publisherStats").hidden && el("dateScope").hidden,"no other controls");
    check(cards().length===11 && fits(),"all positions");
    check(!el("labelScope").hidden && el("labelTerm").options.length===3,"recorded terms");
    choose("labelTerm","风速");
    check(cards().length===1 && position()==="M3 #1" && fits(),"term from a compressed text map");
    check(el("labelProgress").textContent.includes("同站候选收录 1 / 1"),"label coverage");
    el("reset").click();
    check(!el("labelTerm").value && cards().length===11,"reset term");
    check(el("mapTotals").textContent.includes("已查 14 / 14"),"checked count");
    check(el("mapPending").textContent.includes("离线子文件链接 1 条"),"offline count");
    el("mapDetail").querySelector("summary").click();
    check(el("mapLogs").textContent.includes("SHA-256") && el("mapLogs").textContent.includes("gzip") && fits(),"audit");
    el("mapDetail").querySelector("summary").click();
    choose("filter","M1#1");
    check(cards().length===1 && position()==="M1 #1","first match");
    check(cards()[0].textContent.includes("新闻发布时间") && cards()[0].textContent.includes("未标明时区"),"dates");
    choose("filter","m1 #10");
    check(cards().length===1 && position()==="M1 #10","exact position");
    check(cards()[0].querySelector("blockquote").textContent.includes("HF-27"),"passage");
    el("lang").click();
    check(cards().length===1 && cards()[0].textContent.includes("News title") && fits(),"English label");
    el("cards").querySelector(".headlineActions button").click();
    check(cards().length===1 && el("filter").value==="M1 #10" && fits(),"locate result");
    check(el("cards").querySelectorAll(".hit.matchedInput").length===1,"one selected position");
    choose("filter","M1#1");
    check(cards().length===1 && cards()[0].querySelector("h3").textContent.includes("标定补遗"),"single digit");
    el("sitemaps").click();
    choose("facet","label_query");
    check(cards().length===1 && !cards()[0].querySelector("h3 a"),"query withheld");
    choose("facet","label_offline");
    check(cards().length===1 && position()==="M2 #1" && !cards()[0].querySelector("button"),"offline index");
    choose("facet","label_map_only");
    check(cards().length===3 && fits(),"additional URLs");
    el("sourceList").querySelectorAll("button")[3].click();
    check(cards().length===1 && position()==="M3 #1" && fits(),"filter by file");
    el("reset").click();
    choose("facet","label_pending");
    check(cards().length===6,"unread pages");
    choose("facet","label_read");
    check(cards().length===1 && position()==="M1 #10","read pages");
    el("cards").querySelectorAll(".headlineActions button")[1].click();
    check(cards().length===1 && el("facet").value==="excerpt" && el("cards").textContent.includes("HF-27"),"passage");
    el("reset").click();
    check(cards().length===9 && fits(),"all URLs again");
    done("Checks complete");
  } catch (error) { done("Report error "+error.message); }
})();
"""
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(doc, exercise, width)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_publisher_passages_in_chrome(self):
        from tests.test_explore import HOME, HOST, publisher
        from wide_web_search.explore import PublisherPlan, explore

        files = publisher(HOST)
        files[HOME] = b'<a href="/moon1">Moon flight to Mars</a>'
        files[HOME + "moon1"] = (
            "<p>First Moon flight.</p><p>Observation PR‑26 at noon.</p>"
            "<p>New Mars observations.</p>"
        ).encode()
        with patch("wide_web_search.reader.public_dns"), patch("wide_web_search.reader.time.sleep"), patch(
            "wide_web_search.reader.fetch", side_effect=lambda spec, *args, **kw: files[spec.url],
        ):
            first = explore(demo(), PublisherPlan([HOST], ["Moon", "PR-26"], 0, 1))
            doc = explore(first, PublisherPlan([HOST], ["Mars"], 0, 1))
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id);
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const buttons=()=>[...el("visitTerms").querySelectorAll("button")];
    const pass=el("visitSelect");
    const filter=el("filter");
    el("visitTotals").click();
    check(fits() && pass.value==="1" && buttons().length===1,"latest");
    pass.value="-1";
    pass.dispatchEvent(new Event("change"));
    check(buttons().length===3 && el("visitTotals").textContent.includes("1 页有摘录"),"deduplicate");
    buttons()[1].click();
    check(el("cards").querySelector(".chosenPassage").textContent.includes("PR‑26"),"earlier pass");
    el("cards").querySelector(".visitReturn").click();
    check(pass.value==="-1" && document.activeElement===buttons()[1],"back to recap");
    filter.value="my earlier filter";
    filter.dispatchEvent(new Event("input"));
    for (const [i,which,term] of [[1,0,"Mars"],[0,1,"PR‑26"],[0,0,"Moon"]]) {
      pass.value=String(i);
      pass.dispatchEvent(new Event("change"));
      const id=buttons()[which].title;
      buttons()[which].click();
      const quote=el("cards").querySelector(".chosenPassage blockquote");
      check(filter.value===id && el("cards").children.length===1,"single result");
      check(quote && quote.textContent.includes(term),"matching passage");
      check(quote.closest("details").open && document.activeElement===quote && fits(),"opened");
      el("lang").click();
      const goBack=el("cards").querySelector(".visitReturn");
      check(goBack && fits(),"back after language change");
      goBack.click();
      check(pass.value===String(i) && filter.value==="my earlier filter","original filters");
      check(fits() && document.activeElement===buttons()[which],"focus restored");
    }
    done("Checks complete");
  } catch(error) { done("Report error "+error.message); }
})();
"""
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(doc, exercise, width)

    @unittest.skipUnless(CHROME, "set CHROME_BIN to run the report checks")
    def test_pdf_gaps_and_exact_excerpts_in_chrome(self):
        from wide_web_search.demo import pdf_demo

        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id);
    const check=(ok,name)=>{if(!ok) throw new Error(name);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const one=selector=>el("cards").querySelector(selector);
    const all=selector=>[...el("cards").querySelectorAll(selector)];
    const select=key=>{
      el("facet").value=key;
      el("facet").dispatchEvent(new Event("change"));
    };
    el("pdfs").click();
    check(fits() && all(".pdfCard").length===3, "documents");
    select("pdf_unquoted_filter");
    check(all(".pdfCard").length===1 && all(".pdfMentions li").length===3, "missing mentions");
    check(one(".pdfMentions a").href.endsWith("#page=11"), "first uncovered page");
    check(one(".pdfMentions strong").textContent.includes("11 / 14"), "occurrence count");
    el("lang").click();
    check(fits() && one(".pdfMentions").textContent.includes("Mentions in excerpts"), "translated gap");
    const jump=all(".pdfJump").pop(), hit=jump.dataset.pdfHit;
    jump.click();
    check(one(".chosenPassage").dataset.hitId===hit && fits(), "right passage");
    check(one(".chosenPassage a").href.endsWith("#page=10"), "PDF page");
    one(".visitReturn").click();
    check(document.activeElement===all(".pdfJump").pop(), "focus restored");
    check(el("facet").value==="pdf_unquoted_filter", "filter restored");
    select("pdf_needs_text");
    check(one(".pdfCard").textContent.includes("No extracted text · 2"), "no OCR");
    check(one(".pdfCard").textContent.includes("7.2 m/s"), "correction");
    select("pdf_pending");
    check(all(".pdfCard").length===1 && !one(".pdfJump") && fits(), "link only");
    done("Checks complete");
  } catch(error) { done("Report error "+error.message); }
})();
"""
        for width in (320, 768, 1280):
            with self.subTest(width=width):
                self.exercise_report(pdf_demo(), exercise, width)

    def exercise_report(self, doc, exercise, width=None):
        original = render.asset

        def fixture(name):
            return original(name) + (exercise if name == "report.js" else "")

        browser_file = self.root / "browser.html"
        with patch.object(render, "asset", side_effect=fixture):
            page_html = render.web_report(doc)
            if width:
                # A desktop window can silently clamp widths below 500px.
                markup = html.escape(page_html, quote=True)
                page_html = (
                    f'<!doctype html><meta charset="utf-8"><body><iframe width="{width}" '
                    f'height="900" srcdoc="{markup}"></iframe></body>'
                )
            browser_file.write_text(page_html, encoding="utf-8")
        process = subprocess.run(
            [
                CHROME, "--headless", "--no-first-run", "--disable-sync",
                "--disable-background-networking", "--user-data-dir=" + str(self.root / "profile"),
                "--dump-dom", browser_file.as_uri(),
            ],
            capture_output=True, encoding="utf-8", timeout=45, check=True,
        )
        result = re.search(r"<body[^>]*>([^<]*)</body>", process.stdout)
        self.assertIsNotNone(result, "Chrome did not complete the report script")
        self.assertEqual(result[1].strip(), "Checks complete")
