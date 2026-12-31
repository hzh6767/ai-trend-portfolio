"""Verify relevance filters against the offline HTML report, including old reports."""

import json
import re
import tempfile
import unittest
from pathlib import Path

from tests import test_mentions
from wide_web_search.demo import demo, pdf_demo
from wide_web_search.render import web_report


def classified():
    doc = pdf_demo()
    for row in doc.results:
        row.pop("focus", None)
        if row["url"].endswith("/daily.pdf"):
            row["focus"] = {"level": "other", "sense": "culture"}
        elif "hn" in row["sources"]:
            row["focus"] = {"level": "primary", "sense": "business"}
        elif "duckduckgo" in row["sources"]:
            row["focus"] = {"level": "related", "sense": "nature", "recovered": True}
        # Leave the errata PDF unclassified to simulate mixed saved records.
    return doc


class FocusReport(unittest.TestCase):
    def test_recovered_is_an_overlapping_subset_and_old_reports_remain_readable(self):
        from wide_web_search.summary import page

        doc = classified()
        changes = page(doc, focus="recovered")
        self.assertEqual(changes["total"], 1)
        self.assertEqual(changes["results"], page(doc, focus="related")["results"])
        self.assertEqual(page(doc, focus="recovered", sense="business")["total"], 0)
        for row in doc.results:
            row.get("focus", {}).pop("recovered", None)
        self.assertEqual(page(doc, focus="recovered")["total"], 0)
        self.assertEqual(page(doc)["total"], len(doc.results))

    def test_every_url_and_original_position_survive_the_default_view(self):
        doc = classified()
        doc.results[0]["focus"]["sense"] = "</script><img src=x>"
        report = web_report(doc)
        payload = re.search(
            r'<script type="application/json" id="data">(.*?)</script>', report, re.S
        )
        self.assertIsNotNone(payload)
        self.assertEqual(json.loads(payload[1])["results"], doc.results)
        self.assertNotIn("</script><img src=x>", report)

    def check_browser(self, doc, exercise, widths):
        with tempfile.TemporaryDirectory() as tmp:
            self.root = Path(tmp)
            for width in widths:
                with self.subTest(width=width):
                    test_mentions.Mentions.exercise_report(self, doc, exercise, width)

    @unittest.skipUnless(test_mentions.CHROME, "set CHROME_BIN to run the report checks")
    def test_focus_recovery_and_exact_evidence(self):
        exercise = r"""
;(() => {
  const done=text=>window.parent.document.body.textContent=text;
  try {
    const el=id=>document.getElementById(id), one=s=>document.querySelector(s);
    const check=(v,label)=>{if(!v)throw new Error(label);};
    const fits=()=>document.documentElement.scrollWidth<=document.documentElement.clientWidth+1;
    const count=()=>document.querySelectorAll("#cards article").length;
    const button=key=>one('[data-focus="'+key+'"]');
    const pick=(id,value)=>{
      el(id).value=value;
      el(id).dispatchEvent(new Event(id==="filter"?"input":"change"));
    };
    const weak=JSON.parse(el("data").textContent).results.find(x=>x.focus?.level==="other");
    check(count()===3 && one(".focus-primary") && one(".focus-related"),"default and unclassified");
    check(!one(".focus-other") && el("focusStatus").textContent.includes("1 条") && fits(),"hidden");
    pick("filter","daily.pdf");
    check(count()===1 && one(".focus-other"),"explicit search includes weak matches");
    pick("filter","");
    check(count()===3,"restore automatic mode");
    button("all").click();
    check(count()===4 && one(".focus-other"),"all");
    button("other").click();
    check(count()===1 && one(".focus-other").textContent.includes("文化与作品"),"weak");
    check(!button("recovered").hidden,"recovered available");
    button("recovered").click();
    check(count()===1 && one(".focus-related") && fits(),"recovered subset");
    button("related").click();
    check(count()===1 && one(".focus-related"),"related");
    pick("focusSense","business");
    check(!count() && !el("focusClear").hidden,"intersect meaning and level");
    el("focusClear").click();
    check(count()===4 && !el("focusSense").value,"clear both filters");
    pick("facet","excerpt");
    pick("focusSense","culture");
    check(count()===1 && one(".focus-other"),"existing facet");
    el("lang").click();
    check(el("focusSense").value==="culture" && one(".focus-other").textContent.includes("Arts"),"English");
    check(button("all").getAttribute("aria-pressed")==="true" && fits(),"translated controls");
    el("reset").click();
    check(count()===3 && !el("facet").value,"reset");
    button("primary").click();
    pick("focusSense","business");
    check(count()===1 && one(".focus-primary"),"primary");
    pick("filter",weak.id);
    check(el("focusScope").hidden && count()===1 && one(".focus-other"),"ID bypass");
    pick("filter","");
    check(el("focusSense").value==="business" && count()===1 && one(".focus-primary"),"restore");
    el("pdfs").click();
    check(el("focusScope").hidden && one(".pdfJump"),"PDF tab");
    pick("facet","pdf_unquoted_filter");
    const jump=one(".pdfJump");
    jump.click();
    check(one(".chosenPassage").dataset.hitId===jump.dataset.pdfHit && fits(),"exact excerpt");
    one(".visitReturn").click();
    check(el("facet").value==="pdf_unquoted_filter","return");
    el("results").click();
    check(el("focusSense").value==="business" && one(".focus-primary") && fits(),"back to results");
    done("Checks complete");
  } catch(e) { done("Report error "+e.message); }
})();
"""
        self.check_browser(classified(), exercise, [320, 768, 1280])

    @unittest.skipUnless(test_mentions.CHROME, "set CHROME_BIN to run the report checks")
    def test_report_without_classification(self):
        doc = demo()
        for row in doc.results:
            row.pop("focus", None)
        exercise = r"""
;(() => {
  const all=JSON.parse(document.getElementById("data").textContent).results;
  const ok=document.getElementById("focusScope").hidden &&
    document.querySelectorAll("#cards article").length===all.length;
  window.parent.document.body.textContent=ok?"Checks complete":"Legacy report changed";
})();
"""
        self.check_browser(doc, exercise, [320])
