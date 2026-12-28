"""Offline publisher lists. A link caption can be a lead but never a verified passage."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_feeds import command
from tests.test_reader import RULES
from tests.test_syndication import RSS
from wide_web_search.combine import combine
from wide_web_search.demo import demo, feed_demo, headline_demo, update_demo
from wide_web_search.details import phrase
from wide_web_search.exchange import load
from wide_web_search.feeds import read_feeds
from wide_web_search.headline_index import item_page
from wide_web_search.headline_parser import MAX_MATCHES, scan
from wide_web_search.headlines import read_headlines
from wide_web_search.mentions import mentions
from wide_web_search.reader import read_pages
from wide_web_search.render import export
from wide_web_search.summary import page
from wide_web_search.transport import FetchError

PAGE = "https://example.org/latest/"
LIST = """
<!doctype html><html><head><title>Publisher</title></head>
<body><nav><a href="/about">Lunar office</a></nav>
<p><a href="post">Moon report</a></p>
<p><a href="/new?utm_source=home">Lunar bulletin</a></p>
<a href="https://elsewhere.example.org/post">Moon on another host</a>
<a href="?token=private">Lunar archive</a>
<a href="/reports/one.pdf">Lunar PDF</a>
<a href="#section">Lunar section</a>
<a href="http://example.org/plain">Moon over HTTP</a>
<a href="javascript:void(0)">Moon in a widget</a>
<a href="/unrelated">Weather</a>
<a href="/no-caption"><img src="/cover.png"></a>
<a href="/hidden" hidden>Moon not shown</a>
<a href="/blocked" rel="nofollow">Moon restricted</a>
<a href="/download" download>Moon download</a>
</body></html>
"""


def find(text, *terms):
    return scan(text, PAGE, {t: phrase(t) for t in terms or ("Moon", "Lunar")})


class Captions(unittest.TestCase):
    def test_classify_every_position_without_saving_raw_href_or_query_strings(self):
        data = find(LIST)
        self.assertEqual(data["anchors"], 14)
        self.assertEqual(data["examined"], 10)
        self.assertEqual(data["skipped"], {"unlabeled": 1, "hidden": 1, "restricted_link": 2})
        self.assertEqual(data["matches"], 9)
        self.assertEqual([i["status"] for i in data["items"]], [
            "navigation", "candidate", "candidate", "off_host", "query", "other_format",
            "same_page", "http", "unusable",
        ])
        self.assertEqual(data["items"][1]["url"], PAGE + "post")
        self.assertEqual(data["items"][2]["url"], "https://example.org/new")
        self.assertEqual(data["items"][3]["url"], "https://elsewhere.example.org/post")
        raw = json.dumps(data)
        for hidden in ("private", "javascript:", "not shown", "Moon download", "utm_source", "href"):
            self.assertNotIn(hidden, raw)

    def test_nested_hidden_markup_and_margins_do_not_leak_into_other_titles(self):
        data = find("""
        <div class="site-footer"><nav hidden><div>Menu</div><a href="/a">Moon</a></nav>
        <a href="/b">Moon footer</a></div>
        <aside><div><a href="/c">Moon nearby</a></div></aside>
        <article><header><a href="/d">Moon <span hidden>Secret</span> News</a></header></article>
        <form><a href="/e">Moon hidden</a></form>
        <div style="display:none"><a href="/f">Moon hidden</a></div>
        <div aria-hidden="true"><a href="/g">Moon hidden</a></div>
        <p role="contentinfo"><a href="/h">Moon footer</a></p>
        <a href="/i">Lunar report</a>""")
        self.assertEqual([x["rank"] for x in data["items"]], [2, 3, 4, 8, 9])
        self.assertEqual([x["region"] for x in data["items"]], ["nav", "aside", "body", "footer", "body"])
        self.assertEqual(data["items"][2]["title"], "Moon News")
        self.assertEqual(data["skipped"], {"hidden": 4})

    def test_desktop_submenus_and_mobile_navigation_stay_separate_from_the_news(self):
        data = find("""
        <div class="submenu_wrapper"><div class="submenu_container clearfix">
          <a href="/tour">Moon</a></div></div>
        <div class="siteNav"><a href="/index">Lunar</a></div>
        <section role="menubar"><a href="/mobile">Moon</a></section>
        <menu><li><a href="/all">Moon</a></li></menu>
        <div class="science-navigation2"><a href="/report">Lunar navigation</a></div>
        <article class="naval-research"><a href="/voyage">Moon voyage</a></article>""")
        self.assertEqual([row["status"] for row in data["items"]], ["navigation"] * 4 + ["candidate"] * 2)

    def test_accessible_names_image_alternatives_and_word_boundaries(self):
        page = """
        <a href="one"><span>Mo</span>on mission</a>
        <a href="two" aria-label="Moon mission">read</a>
        <a href="three" title="Moon news">go</a>
        <a href="four"><img src="/image" alt="月球探测"></a>
        <a href="five">Moonbeam</a><a href="six">Martian Moons</a>
        <a href="seven"><img src="/cover" hidden alt="Moon"></a>"""
        rows = find(page, "Moon", "月球")["items"]
        self.assertEqual([r["field"] for r in rows], ["caption", "aria", "title", "alt"])
        self.assertEqual(rows[-1]["title"], "月球探测")

    def test_distinct_terms_across_labels_keep_one_position_without_combining_unrelated_phrases(self):
        html = """<a href="/new" title="2025-07-03" aria-label="SLIM">
              Moon<img alt="月面图"><img alt="霜层"></a>"""
        data = find(html, "Moon", "SLIM", "2025-07-03", "月面", "月面图 霜层")
        self.assertEqual(data["matches"], 1)
        row = data["items"][0]
        self.assertEqual(row["terms"], ["Moon"])
        self.assertEqual(row["matched"], ["Moon", "SLIM", "2025-07-03", "月面"])
        self.assertEqual([other["field"] for other in row["other_labels"]], ["aria", "title", "alt"])
        self.assertEqual(row["not_shown"], [])

    def test_distant_matches_retain_separate_continuous_labels_and_expose_overflow(self):
        text = ("。" * 600).join(["月面", "卫星", "天文", "物理", "材料"])
        row = find(f'<a href="/new">{text}</a>', "月面", "卫星", "天文", "物理", "材料")["items"][0]
        self.assertEqual(row["not_shown"], ["材料"])
        self.assertEqual(len(row["other_labels"]), 3)
        for label in (row, *row["other_labels"]):
            self.assertEqual(label["title"], text[label["start"]:label["start"] + len(label["title"])])
            self.assertEqual(len(label["terms"]), 1)

    def test_do_not_follow_a_cross_site_base_or_a_supplied_credential(self):
        page = """
        <base href="https://example.net/">
        <a href="news">Moon</a><a href="https://user:key@example.net/story">Moon</a>
        <a href="http://127.0.0.1/">Moon</a><a href="file:///tmp/example">Moon</a>"""
        result = find(page)
        self.assertEqual([r["status"] for r in result["items"]], ["off_host"] + ["unusable"] * 3)
        self.assertNotIn("user:key", json.dumps(result))

    def test_restrictions_anywhere_on_a_page_cancel_all_extraction(self):
        for blocked in ('<input type="password">', '<meta name="robots" content="nofollow">',
                        '<meta name="WideWebSearch" content="noai">',
                        '<meta name="robots" content="max-snippet:0">'):
            with self.assertRaises(FetchError) as err:
                find(LIST + blocked)
            self.assertEqual(err.exception.reason, "publisher_restriction")

    def test_report_matches_beyond_the_limit_and_late_caption_terms(self):
        rows = find('<a href="/read">Moon</a>' * (MAX_MATCHES + 2))
        self.assertEqual(len(rows["items"]), MAX_MATCHES)
        self.assertEqual((rows["matches"], rows["remaining"]), (MAX_MATCHES + 2, 2))
        title = "ﬀ月" * 600 + " Moon mission"
        match = find(f'<a href="/long">{title}</a>')["items"][0]
        self.assertIn("Moon", match["title"])
        self.assertEqual(title[match["start"]:], match["title"])
        self.assertEqual(match["length"], len(title))

    def test_substantive_destinations_survive_long_navigation_and_duplicate_sections(self):
        front = '<nav>' + '<a href="/archive">Moon</a>' * 501 + '</nav>'
        front += '<a href="/same">Moon</a>' * 501
        front += '<a href="https://example.net/news">Moon</a><a href="/last">Moon</a>'
        keys = {"Moon": phrase("Moon")}
        data = scan(front, PAGE, keys, max_matches=2)
        self.assertEqual([x["rank"] for x in data["items"]], [502, 1004])
        self.assertEqual(data["candidate_urls"], 2)
        self.assertEqual(data["omitted_matches"], {"navigation": 501, "candidate": 500, "off_host": 1})
        self.assertEqual(data["remaining"], 1002)
        more = scan(front, PAGE, keys, max_matches=3)
        self.assertEqual([x["rank"] for x in more["items"]], [502, 503, 1004])
        all_items = scan(front, PAGE, keys, max_matches=1004)
        self.assertEqual(all_items["remaining"], 0)
        self.assertEqual(len(all_items["items"]), 1004)

    def test_late_labels_improve_keyword_coverage_without_trading_distinct_destinations(self):
        html = """
            <a href="/same">Moon</a><a href="/two">Moon</a>
            <a href="/same">Tides</a><a href="/same">Tides</a>"""
        patterns = {t: phrase(t) for t in ("Moon", "Tides")}
        data = scan(html, PAGE, patterns, max_matches=2)
        self.assertEqual([r["rank"] for r in data["items"]], [2, 3])
        self.assertEqual(data["candidate_urls"], 2)
        self.assertEqual(data["candidate_positions"], {"Moon": 2, "Tides": 2})
        # For a larger page, the late candidate can cover both terms in one slot.
        html += '<a href="/three">Moon</a>' * 600 + '<a href="/four">Moon tides</a>'
        data = scan(html, PAGE, patterns, max_matches=1)
        self.assertEqual(data["items"][0]["rank"], 605)
        self.assertEqual(data["matched_positions"], {"Moon": 603, "Tides": 3})

    def test_wider_alternative_cannot_displace_a_previously_covered_term(self):
        html = '<a href="/a">Moon</a>' + '<a href="/b">Tides and currents</a>' * 18
        keys = {t: phrase(t) for t in ("Moon", "tides", "currents")}
        data = scan(html, PAGE, keys, max_matches=1)
        self.assertEqual([r["rank"] for r in data["items"]], [1])
        self.assertEqual(data["matched_positions"], {"Moon": 1, "tides": 18, "currents": 18})

    def test_a_late_base_applies_to_the_entire_page_before_prioritizing_candidates(self):
        data = scan(
            '<a href="/early">Moon</a><base href="https://example.net/">'
            '<a href="https://example.org/new">Moon</a>', PAGE, {"Moon": phrase("Moon")}, max_matches=1,
        )
        self.assertEqual(data["items"][0]["rank"], 2)
        self.assertEqual(data["omitted_matches"], {"off_host": 1})
        self.assertEqual(data["candidate_urls"], 1)

    def test_partial_markup_and_ordinary_links_keep_their_order(self):
        rows = find('<a href="/one">Moon one<a href="/two">Moon two<a href="/three">Moon three')
        self.assertEqual([x["title"] for x in rows["items"]], ["Moon one", "Moon two", "Moon three"])
        with self.assertRaises(FetchError):
            find('<div hidden>' * 140 + LIST)


class PublisherLists(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "unpublished-name.html"
        self.file.write_text(LIST, encoding="utf-8")
        self.base = self.root / "baseline"
        self.out = self.root / "enriched"
        export(demo(), self.base)
        for name in ("public_dns", "time.sleep"):
            mock = patch("wide_web_search.reader." + name)
            mock.start()
            self.addCleanup(mock.stop)
        block = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("offline"))
        block.start()
        self.addCleanup(block.stop)

    def listing(self, **kwargs):
        return read_headlines(
            self.base, snapshots=[(PAGE, self.file)], terms=["Moon", "Lunar"], **kwargs
        )

    def test_offline_inspection_preserves_coverage_and_keeps_link_labels_out_of_mentions(self):
        before = load(self.base)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("network")):
            doc = self.listing()
            export(doc, self.out)
        totals = doc.audit["headline_coverage"]
        self.assertEqual(totals["anchors"], 14)
        self.assertEqual(totals["pending_pages"], 2)
        self.assertEqual(totals["additional_urls"], 2)
        self.assertEqual(totals["counts"]["candidate"], 2)
        self.assertEqual(doc.audit["pending_web_queries"], before.audit["pending_web_queries"])
        self.assertEqual(doc.audit["attempts"], before.audit["attempts"])
        self.assertEqual(doc.audit["term_coverage"], before.audit["term_coverage"])
        self.assertEqual(mentions(doc, "Lunar bulletin")["total"], 0)
        self.assertEqual(item_page(doc, "H1#2")["total"], 1)
        self.assertEqual(item_page(doc, status="additional")["total"], 2)
        self.assertEqual(item_page(doc, status="known")["total"], 0)
        self.assertEqual(page(doc, headline="H1#1")["total"], 0)
        self.assertEqual(page(doc, headline="H1#2")["results"][0]["match_type"], "link_only")
        self.assertEqual(page(doc, headline="H1#2")["results"][0]["matching_hit"]["via"], PAGE)
        self.assertEqual(doc.hits, load(self.out).hits)
        self.assertEqual(doc.results, load(self.out).results)
        self.assertNotIn("unpublished-name", json.dumps(doc.audit))
        self.assertNotIn("private", json.dumps(doc.audit))

    def test_only_the_selected_list_is_fetched_and_no_destinations_are_opened(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, LIST.encode()]) as get:
            doc = read_headlines(self.base, urls=[PAGE], terms=["Moon", "Lunar"])
        self.assertEqual([c.args[0].url for c in get.call_args_list], [
            "https://example.org/robots.txt", PAGE,
        ])
        self.assertTrue(get.call_args_list[-1].kwargs["discovery"])
        self.assertEqual(doc.hits[-1]["via"], PAGE)
        self.assertEqual(doc.hits[-1]["kind"], "outbound_link")

    def test_shared_homepage_is_used_once_by_feeds_and_headlines(self):
        home = b'<link rel="alternate" type="application/rss+xml" href="/rss">' + LIST.encode()
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, home, RSS]) as get:
            doc = read_feeds(self.base, publishers=["example.org"], terms=["Moon"], headlines=True)
        self.assertEqual([c.args[0].url for c in get.call_args_list], [
            "https://example.org/robots.txt", "https://example.org/", "https://example.org/rss",
        ])
        self.assertEqual(doc.audit["headlines"][0]["input"], "publisher")
        self.assertEqual(doc.audit["headlines"][0]["url"], "https://example.org/")
        self.assertEqual(doc.audit["feed_coverage"]["examined"], 3)
        self.assertEqual(doc.audit["headline_coverage"]["urls"], 1)
        self.assertEqual(doc.hits[-1]["url"], "https://example.org/post")

    def test_no_advertised_feed_and_restrictions_have_distinct_outcomes(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, LIST.encode()]):
            doc = read_feeds(self.base, publishers=["example.org"], terms=["Moon"], headlines=True)
        self.assertEqual(doc.audit["publisher_checks"][0]["status"], "none")
        self.assertEqual(doc.audit["headline_coverage"]["urls"], 1)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, FetchError("http_403", stop=True)]):
            failed = read_feeds(self.base, publishers=["example.org"], terms=["Moon"], headlines=True)
        self.assertEqual(failed.audit["headlines"][0]["reason"], "http_403")
        self.assertEqual(failed.audit["headline_coverage"]["errors"], 1)
        export(failed, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("must stay stopped")):
            again = read_headlines(self.out, urls=[PAGE])
        self.assertEqual(again.audit["headlines"][-1]["reason"], "host_stopped")

    def test_read_only_one_selected_candidate_and_reindex_excerpts(self):
        export(self.listing(), self.out)
        with patch("wide_web_search.reader.fetch", side_effect=[
            RULES, b"<title>Actual report</title><p>Moon orbit corrections.</p>",
        ]) as fetch:
            doc = read_pages(self.out, ["example.org"], headline="H1#2")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.args[0].url, PAGE + "post")
        self.assertEqual(doc.audit["headline_coverage"]["with_excerpts"], 1)
        self.assertEqual(doc.audit["headline_coverage"]["pending_pages"], 1)
        self.assertEqual(doc.audit["headline_coverage"]["additional_urls"], 2)
        self.assertEqual(item_page(doc, status="pending")["items"][0]["rank"], 3)
        read = item_page(doc, status="read")["items"][0]
        self.assertEqual(doc.hits[read["first_excerpt"] - 1]["quote"], "Moon orbit corrections.")
        self.assertEqual(mentions(doc, "Moon orbit")["total"], 1)
        self.assertEqual(mentions(doc, "Moon report")["total"], 0)
        self.assertEqual(page(doc, headline="H1#2")["results"][0]["matching_hit"]["title"], "Moon report")

    def test_missing_article_title_does_not_turn_the_link_label_into_an_article_claim(self):
        export(self.listing(), self.out)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Moon orbit corrections.</p>"]):
            doc = read_pages(self.out, ["example.org"], headline="H1#2")
        self.assertEqual(doc.hits[-1]["title"], PAGE + "post")
        self.assertEqual(mentions(doc, "Moon report")["total"], 0)
        self.assertEqual(mentions(doc, "Moon", scope="title")["total"], 0)
        self.assertEqual(mentions(doc, "Moon orbit", scope="quote")["total"], 1)
        self.assertEqual(page(doc, headline="H1#2")["results"][0]["matching_hit"]["title"], "Moon report")

    def test_shared_page_passages_are_not_attributed_to_each_anchor(self):
        self.file.write_text(
            '<a href="/data#a">Moon 1</a><a href="/data#b">Moon 2</a>', encoding="utf-8"
        )
        doc = self.listing()
        self.assertEqual(doc.audit["headline_coverage"]["pending_pages"], 1)
        export(doc, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Moon orbit.</p>"]) as fetch:
            read = read_pages(self.out, ["example.org"], headline="H1#2")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.args[0].url, "https://example.org/data")
        self.assertEqual(read.audit["headline_coverage"]["with_excerpts"], 1)
        self.assertEqual(read.audit["headline_coverage"]["with_shared_page"], 1)
        self.assertEqual(read.audit["publisher_coverage"]["additional_with_excerpt"], 1)
        self.assertEqual(read.audit["publisher_coverage"]["additional_link_only"], 1)
        self.assertEqual(item_page(read, status="read")["items"][0]["rank"], 2)
        shared = item_page(read, status="shared_page")["items"][0]
        self.assertEqual(shared["rank"], 1)
        self.assertEqual(shared["excerpt_url"], "https://example.org/data#b")
        self.assertNotEqual(read.hits[shared["first_excerpt"] - 1]["result_id"], shared["result_id"])
        self.assertEqual(mentions(read, "Moon orbit")["matched_urls"], 1)
        export(read, self.root / "read")
        self.assertEqual(load(self.root / "read").audit["headlines"], read.audit["headlines"])

    def test_read_filter_preserves_exact_host_restriction_and_accepts_no_marginal_links(self):
        export(self.listing(), self.out)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("network")):
            for addr in ("H1#1", "H1#4", "H1#5", "H1#8", "H1#10", "H2", "H1#0", "H1#2#3"):
                with self.assertRaises(ValueError):
                    read_pages(self.out, ["example.org", "elsewhere.example.org"], headline=addr)
            with self.assertRaisesRegex(ValueError, "no unread"):
                read_pages(self.out, ["example.net"], headline="H1#2")

    def test_no_matching_text_for_another_term_leaves_the_headline_term_unchecked(self):
        export(self.listing(), self.out)
        html = b"<p>Moon is visible</p>"
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, html]):
            first = read_pages(self.out, ["example.org"], headline="H1#2", terms=["Jupiter"])
        self.assertEqual(first.audit["headline_coverage"]["pages_with_unchecked_terms"], 1)
        self.assertIn("headline_terms", {g["code"] for g in first.audit["gaps"]})
        self.assertEqual(item_page(first, status="no_matching_text")["total"], 0)
        self.assertEqual(item_page(first, status="other_terms")["total"], 1)
        self.assertEqual(item_page(first, status="unchecked")["items"][0]["term_checks"], {"unchecked": ["Moon"]})
        export(first, self.root / "prior")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, html]):
            second = read_pages(self.root / "prior", ["example.org"], headline="H1#2")
        self.assertEqual(item_page(second, status="quoted")["items"][0]["term_checks"], {"quoted": ["Moon"]})
        self.assertNotIn("headline_terms", {g["code"] for g in second.audit["gaps"]})
        self.assertEqual(second.audit["headline_coverage"]["pages_with_unchecked_terms"], 0)

    def test_cooldown_and_no_matching_text_remain_visible(self):
        export(self.listing(), self.out)
        failure = FetchError("rate_limited", delay=10, stop=True)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, failure]) as get:
            doc = read_pages(self.out, ["example.org"], headline="H1")
        self.assertEqual(get.call_count, 2)
        self.assertEqual(doc.audit["headline_coverage"]["deferred_pages"], 1)
        self.assertEqual(item_page(doc, status="error")["total"], 1)
        self.assertEqual(item_page(doc, status="pending")["total"], 0)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Weather only</p>"]):
            empty = read_pages(self.out, ["example.org"], headline="H1#2")
        self.assertEqual(item_page(empty, status="no_matching_text")["total"], 1)
        self.assertEqual(item_page(empty, status="no_match")["items"][0]["term_checks"], {"no_match": ["Moon"]})
        self.assertEqual(empty.audit["headline_coverage"]["with_excerpts"], 0)

    def test_combined_publisher_groups_count_distinct_urls_once(self):
        code, info = command("demo", "--headlines", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertTrue(info["demo"])
        self.assertEqual(info["headline_coverage"]["extra_labels"], 1)
        item = command("headline-items", self.out, "--headline", "H2#1")[1]["items"][0]
        self.assertEqual(item["matched"], ["海风观测站", "风速"])
        self.assertEqual(item["other_labels"][0]["title"], "风速测量曲线")
        hit = command("inspect", self.out, "--headline", "H2#1")[1]["results"][0]["matching_hit"]
        self.assertEqual(hit["headline"]["terms"], ["海风观测站"])
        self.assertEqual(command("mentions", self.out, "风速测量曲线")[1]["total"], 0)
        groups = dict(info["publisher_coverage"])
        self.assertTrue(groups.pop("boundary"))
        self.assertEqual(groups, dict(
            baseline_urls=2, combined_urls=6, additional_urls=4, both=1,
            feed_only=2, headline_only=1, known=1,
            additional_with_excerpt=0, additional_link_only=1,
            additional_with_summary=1, additional_title_only=2,
        ))
        report = (self.out / "report.md").read_text(encoding="utf-8")
        self.assertIn("去重后新增 4 个", report)
        self.assertIn("命中 7 个", report)
        self.assertIn("| H2 | https://example.org/updates/ | checked |", report)
        for group, count in [("additional", 4), ("both", 1), ("headline_only", 1), ("feed_only", 2), ("known", 1)]:
            code, result = command("inspect", self.out, "--publisher-group", group)
            self.assertEqual((code, result["total"]), (0, count))
            if group != "additional":
                self.assertEqual({r["publisher_group"] for r in result["results"]}, {group})
        both = command("inspect", self.out, "--publisher-group", "both", "--headline", "H2#1")[1]
        self.assertEqual(both["results"][0]["url"], "https://example.org/data")
        self.assertEqual(both["results"][0]["matching_observations"], 1)
        self.assertEqual(command("inspect", self.base, "--publisher-group", "known")[0], 2)
        self.assertTrue(command("verify", self.out)[1]["ok"])

    def test_reading_an_article_changes_excerpts_without_changing_how_the_url_was_found(self):
        doc = headline_demo()
        export(doc, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, "<p>海风观测站校准表</p>".encode()]):
            updated = read_pages(self.out, ["example.org"], headline="H1#10")
        self.assertEqual(updated.audit["publisher_coverage"], {
            **doc.audit["publisher_coverage"], "additional_with_excerpt": 1, "additional_link_only": 0,
        })
        row = page(updated, publisher_group="headline_only")["results"][0]
        self.assertEqual(row["matching_observations"], 2)
        self.assertEqual(page(updated, publisher_group="headline_only", feed="F1")["total"], 0)
        self.assertEqual(page(updated, publisher_group="both", feed="F1#10")["total"], 1)
        self.assertEqual(page(updated, publisher_group="known", headline="H1#2")["total"], 1)
        self.assertEqual(page(updated, publisher_group="additional", headline="H1#2")["total"], 0)
        export(updated, self.root / "read")
        code, response = command("mentions", self.root / "read", "校准表", "--publisher-group", "headline_only")
        self.assertEqual((code, response["matched_urls"]), (0, 1))
        self.assertEqual(response["publisher_group"], "headline_only")
        self.assertEqual(command("mentions", self.root / "read", "校准表", "--publisher-group", "both")[1]["total"], 0)

    def test_comparison_in_reports_with_one_publisher_channel(self):
        feeds = feed_demo()
        self.assertEqual(feeds.audit["publisher_coverage"]["feed_only"], 3)
        self.assertEqual(page(feeds, publisher_group="known")["total"], 1)
        links = self.listing()
        self.assertEqual(links.audit["publisher_coverage"]["headline_only"], 2)
        self.assertEqual(page(links, publisher_group="additional")["total"], 2)
        with self.assertRaises(ValueError):
            page(links, publisher_group="other")

    def test_cli_offline_snapshot_pagination_and_exact_link(self):
        args = ("headlines", self.base, "--snapshot", PAGE, self.file,
                "--term", "Moon", "--term", "Lunar", "--out", self.out)
        code, result = command(*args)
        self.assertEqual(code, 0)
        self.assertEqual(result["headline_coverage"]["pending_pages"], 2)
        first = command("headline-items", self.out, "--top", 2)[1]
        self.assertEqual(first["next_offset"], 2)
        self.assertEqual([x["rank"] for x in first["items"]], [1, 2])
        second = command("headline-items", self.out, "--top", 2, "--offset", 2)[1]
        self.assertEqual([x["rank"] for x in second["items"]], [3, 4])
        last = command("headline-items", self.out, "--top", 2, "--offset", 8)[1]
        self.assertIsNone(last["next_offset"])
        self.assertEqual(command("headline-items", self.out, "--headline", "H1#10")[0], 2)
        self.assertEqual(command("headline-items", self.out, "--top", 101)[0], 2)
        self.assertEqual(command("headline-items", self.out, "--offset", -1)[0], 2)
        self.assertEqual(command("inspect", self.out, "--headline", "H2")[0], 2)
        item = command("inspect", self.out, "--headline", "H1#2")[1]["results"][0]
        code, detail = command("inspect", self.out, "--id", item["id"], "--headline", "H1#2")
        self.assertEqual((code, len(detail["observations"])), (0, 1))
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Moon</p>"]):
            code, read = command("read", self.out, "--headline", "H1#2", "--host", "example.org",
                                 "--out", self.root / "read")
        self.assertEqual((code, read["headline_coverage"]["with_excerpts"]), (0, 1))
        self.assertTrue(command("verify", self.root / "read")[1]["ok"])
        self.assertEqual(command(*args)[0], 2)

    def test_join_and_extend_two_pages_with_same_local_reference(self):
        export(self.listing(), self.out)
        other = self.root / "other"
        export(update_demo(), other)
        extra = read_headlines(other, snapshots=[(PAGE, self.file)], terms=["Moon"])
        export(extra, self.root / "second")
        combined = combine([self.out, self.root / "second"])
        self.assertEqual([p["ref"] for p in combined.audit["headlines"]], ["R1/H1", "R2/H1"])
        self.assertEqual(item_page(combined, "R2/H1#2")["items"][0]["via"], PAGE)
        self.assertEqual(page(combined, headline="R2/H1#2", batch="R1")["total"], 0)
        self.assertEqual(page(combined, headline="R2/H1#2", batch="R2")["total"], 1)
        self.assertEqual(page(combined, headline="R2/H1", change="repeat")["total"], 1)
        with self.assertRaisesRegex(ValueError, "unknown headline"):
            page(combined, headline="H1")
        merged = self.root / "combined"
        export(combined, merged)
        # Moving an otherwise identical anchor should not create a textual change.
        self.file.write_text('<a href="/intro">Intro</a>' + LIST, encoding="utf-8")
        third = read_headlines(merged, snapshots=[(PAGE, self.file)], terms=["Moon"])
        self.assertEqual(third.audit["headlines"][-1]["ref"], "R3/H3")
        self.assertEqual(third.hits[-1]["contribution"], "repeat")
        self.assertEqual(page(third, headline="R3/H3#3")["total"], 1)
        export(third, self.root / "joined")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Moon orbit</p>"]):
            final = read_pages(self.root / "joined", ["example.org"], headline="R2/H1#2")
        self.assertEqual(final.audit["headline_coverage"]["with_excerpts"], 1)
        self.assertEqual(item_page(final, status="read")["total"], 3)
        self.assertEqual(item_page(final, status="pending")["total"], 1)

    def test_all_inputs_and_nonempty_destination_checked_before_contact(self):
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("network")):
            for address in (
                "http://example.org/", "file:///tmp/report.html", "https://user@host.example.org/x",
                "https://example.org/news?key=private", "https://example.org/#archive",
                "https://localhost/", "https://example.org:9000/home", "https://example.org/a.pdf",
            ):
                with self.assertRaises(ValueError):
                    read_headlines(self.base, urls=[PAGE, address])
            for args in (
                {}, {"urls": [PAGE] * 2}, {"urls": [PAGE], "snapshots": [(PAGE, self.root)]},
                {"urls": [PAGE], "timeout": 0}, {"urls": [PAGE], "terms": [""]},
                {"urls": [PAGE], "terms": ["Moon"] * 49}, {"urls": [PAGE] * 5},
            ):
                with self.assertRaises(ValueError):
                    read_headlines(self.base, **args)
            code, error = command("headlines", self.base, "--url", PAGE, "--out", self.base)
            self.assertEqual(code, 2)
            self.assertIn("not empty", error["error"])
            with self.assertRaisesRegex(ValueError, "publisher"):
                read_feeds(self.base, urls=["https://example.org/rss"], headlines=True)

    def test_cli_custom_retention_reports_lost_urls_separately_from_repeated_links(self):
        self.file.write_text('<a href="/one">Moon</a>' * 2 + '<a href="/two">Moon</a>', encoding="utf-8")
        args = ("headlines", self.base, "--snapshot", PAGE, self.file, "--term", "Moon", "--max-matches")
        code, small = command(*args, 1, "--out", self.out)
        self.assertEqual(code, 0)
        self.assertEqual(small["headlines"][0]["remaining"], 2)
        self.assertEqual(small["headlines"][0]["unindexed_urls"], 1)
        self.assertEqual(small["headline_coverage"]["pages_with_unindexed_urls"], 1)
        self.assertIn("headline_limit", {g["code"] for g in small["gaps"]})
        self.assertNotIn("headline_other", {g["code"] for g in small["gaps"]})
        code, larger = command(*args, 2, "--out", self.root / "large")
        self.assertEqual(code, 0)
        self.assertEqual(larger["headlines"][0]["remaining"], 1)
        self.assertEqual(larger["headlines"][0]["unindexed_urls"], 0)
        self.assertEqual(larger["headlines"][0]["sha256"], small["headlines"][0]["sha256"])
        self.assertEqual(item_page(load(self.root / "large"), "H1#3")["items"][0]["url"], "https://example.org/two")
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("no requests")):
            for limit in (0, True, -1, 10001):
                with self.assertRaisesRegex(ValueError, "max-matches"):
                    read_headlines(self.base, urls=[PAGE, PAGE + "two"], max_matches=limit)

    def test_no_result_text_from_links_and_accurate_limit_status(self):
        original = demo()
        self.file.write_text(
            '<a href="wind">海风观测站更正</a><a href="new">海风观测站风速</a>', encoding="utf-8",
        )
        with patch("wide_web_search.headlines.MAX_LINES", 1):
            doc = read_headlines(self.base, snapshots=[("https://example.org/", self.file)])
        self.assertEqual(doc.audit["headline_coverage"]["additional_urls"], 0)
        self.assertEqual(doc.audit["headline_coverage"]["counts"]["over_limit"], 1)
        self.assertEqual(item_page(doc, status="known")["total"], 1)
        self.assertIn("headline_limit", {g["code"] for g in doc.audit["gaps"]})
        self.assertEqual(mentions(doc, "更正")["total"], 0)
        self.assertEqual([x["urls"] for x in original.audit["details"]],
                         [x["urls"] for x in doc.audit["details"]])

    def test_rejected_and_empty_siblings_are_audited_separately(self):
        with patch("wide_web_search.reader.fetch", side_effect=[
            RULES, LIST.encode(), b"<html>empty</html>",
            b'<meta name="robots" content="noindex">', b"\xff\xff",
        ]):
            doc = read_headlines(
                self.base, urls=[PAGE + str(i) for i in range(4)], terms=["Moon"],
            )
        logs = doc.audit["headlines"]
        self.assertEqual([r["status"] for r in logs], ["checked", "empty", "error", "error"])
        self.assertEqual([r["reason"] for r in logs[2:]], ["publisher_restriction", "unsupported_encoding"])
        self.assertEqual(doc.audit["headline_coverage"]["errors"], 2)
        export(doc, self.out)
        self.assertEqual(load(self.out).audit["headlines"], logs)
