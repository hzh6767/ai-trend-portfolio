"""End-to-end publisher continuations. All requests use local synthetic responses."""

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from tests.test_feeds import command
from tests.test_reader import RULES
from wide_web_search.demo import demo
from wide_web_search.engine import search
from wide_web_search.exchange import load
from wide_web_search.explore import PublisherPlan, explore
from wide_web_search.integrity import verify
from wide_web_search.render import export
from wide_web_search.summary import summary
from wide_web_search.transport import FetchError

HOST = "reports.test"
OTHER = "news.test"
HOME = f"https://{HOST}/"


def publisher(host):
    site = "https://" + host + "/"
    return {
        site + "robots.txt": RULES + f"Sitemap: {site}index.xml\n".encode(),
        site: b"""<html><head>
        <link type="application/rss+xml" rel="alternate" href="/a.xml">
        <link type="application/rss+xml" rel="alternate" href="/b.xml">
        <link type="application/rss+xml" rel="alternate" href="/c.xml">
        <link type="application/rss+xml" rel="alternate" href="https://other.test/more.xml">
        </head><body><main><a href="/moon1">Moon mission</a><a href="/moon2">Moon plan</a>
        <a href="/moon3">Moon observations</a><a href="/moon4">Moon history</a>
        <a href="https://other.test/live">Moon news</a></main></body></html>""",
        **{
            site + letter + ".xml": f"""<rss version="2.0"><channel>
            <title>Station report {letter}</title>
            <item><title>Moon report</title><link>{site}bulletin-{letter}</link>
            <description>Moon observer {letter} published data.</description></item>
            </channel></rss>""".encode()
            for letter in "abc"
        },
        site + "index.xml": f"""<sitemapindex><sitemap><loc>{site}recent.xml</loc></sitemap>
        <sitemap><loc>{site}archive.xml</loc></sitemap></sitemapindex>""".encode(),
        site + "recent.xml": f"<urlset><url><loc>{site}moon-eclipse</loc></url></urlset>".encode(),
        site + "archive.xml": f"<urlset><url><loc>{site}moon-archive</loc></url></urlset>".encode(),
        site + "moon-eclipse": b"<article><p>The Moon emerged after the eclipse.</p></article>",
        site + "moon-archive": b"<article><p>A Moon record from last year.</p></article>",
        **{site + f"moon{i}": f"<p>Moon observations for day {i}.</p>".encode() for i in range(1, 5)},
        **{site + "bulletin-" + letter: f"<p>Full Moon bulletin {letter}.</p>".encode() for letter in "abc"},
    }


class PublisherCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "original"
        self.out = self.root / "result"
        export(demo(), self.base)
        self.files = {**publisher(HOST), **publisher(OTHER)}
        self.calls = []
        for name in ("time.sleep", "public_dns"):
            mock = patch("wide_web_search.reader." + name)
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch("wide_web_search.reader.fetch", side_effect=self.get)
        mock.start()
        self.addCleanup(mock.stop)

    def get(self, spec, timeout, **kwargs):
        self.calls.append(spec.url)
        self.assertIn(spec.url, self.files)
        resource = self.files[spec.url]
        if isinstance(resource, Exception):
            raise resource
        return resource


class Exploration(PublisherCase):
    def test_shared_policy_and_homepage_reach_all_routes_on_a_single_pass(self):
        doc = explore(load(self.base), PublisherPlan([HOST], ["Moon", "eclipse"], 3, 3))
        run = summary(doc)["exploration"]
        self.assertEqual(self.calls.count(HOME), 1)
        self.assertEqual(self.calls.count(HOME + "robots.txt"), 1)
        self.assertEqual(len(self.calls), run["plan"]["request_bound"])
        self.assertEqual([row["url"] for row in doc.audit["reads"]][0], HOME + "moon-eclipse")
        self.assertEqual({row["discovery_channels"][0] for row in doc.audit["reads"]},
                         {"sitemap", "feed", "headline"})
        self.assertEqual([row["status"] for row in doc.audit["reads"]], ["read"] * 3)
        self.assertEqual(run["new_urls"], 8)
        work = run["by_host"][0]
        self.assertEqual((work["maps_left"], work["feeds_left"], work["pages_left"]), (0, 1, 5))
        self.assertTrue(work["can_continue"])
        self.assertEqual(work["next_step"], "continue")
        self.assertTrue(work["map_locations_checked"])
        self.assertTrue(verify(self.base)["ok"])
        export(doc, self.out)
        self.assertEqual(load(self.out).audit["explorations"], doc.audit["explorations"])

    def test_no_publisher_permission_or_invalid_limits_stop_before_any_requests(self):
        with patch("wide_web_search.cli.search") as live:
            for args in (
                [], ["--publisher", "https://reports.test"],
                ["--publisher", HOST, "--publisher", HOST.upper()],
                ["--publisher", HOST, "--read-pages", -1],
                ["--publisher", HOST, "--map-files", 13],
                ["--publisher", HOST, "--publisher-timeout", "nan"],
                ["--publisher", HOST, "--term", "  "],
            ):
                code, _ = command("explore", "Moon", *args, "--out", self.out)
                self.assertEqual(code, 2, args)
            self.assertFalse(live.called)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.calls)

    def test_offline_demo_finds_a_detail_and_disproves_a_label_match(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")), patch(
            "urllib.request.OpenerDirector.open", side_effect=AssertionError("unexpected request")
        ):
            code, _ = command("demo", "--explore", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertFalse(self.calls)
        self.assertTrue(verify(self.out)["ok"])
        doc = load(self.out)
        self.assertTrue(doc.audit["demo"])
        first, second = doc.audit["explorations"]
        self.assertEqual([first["new_urls"], second["new_urls"]], [3, 1])
        self.assertTrue(first["by_host"][0]["can_continue"])
        self.assertFalse(second["by_host"][0]["can_continue"])
        terms = {c["term"]: c for c in first["term_checks"]}
        self.assertEqual((terms["HF-27"]["leads"], terms["HF-27"]["with_excerpt"]), (0, 1))
        terms = {c["term"]: c for c in second["term_checks"]}
        self.assertEqual((terms["HF-99"]["targeted"], terms["HF-99"]["in_text"]), (1, 0))
        dates = terms["2025-07-03"]["excerpts"]
        self.assertEqual(len(dates), 1)
        detail = doc.hits[dates[0]["hit_id"] - 1]
        self.assertEqual(dates[0]["result_id"], detail["result_id"])
        self.assertIn("2025 年 7 月 3 日", detail["quote"])

    def test_offline_plan_separates_publisher_and_provider_budgets(self):
        code, report = command("plan", "Moon", "--publisher", HOST, "--publisher", OTHER,
                               "--budget", 2, "--map-files", 2, "--read-pages", 4)
        self.assertEqual(code, 0)
        self.assertEqual(report["publisher_plan"]["request_bound"], 14)
        self.assertEqual(report["budget"], 2)
        self.assertEqual(report["publisher_plan"]["hosts"], [HOST, OTHER])
        self.assertFalse(self.calls)

    def test_saved_plan_uses_no_network_and_predicts_the_same_request_order_when_nothing_changes(self):
        current = explore(load(self.base), PublisherPlan([HOST, OTHER], ["Moon"], 6, 0))
        current = explore(current, PublisherPlan([HOST, OTHER], ["Moon"], 2, 1))
        export(current, self.out)
        self.calls.clear()
        options = ["--from", self.out, "--publisher", HOST, "--publisher", OTHER, "--read-pages", 4]
        with patch("wide_web_search.cli.search", side_effect=AssertionError("provider")), patch(
            "wide_web_search.reader.PublisherSession._rules", side_effect=AssertionError("publisher")
        ):
            code, view = command("plan", *options)
        self.assertEqual(code, 0)
        self.assertEqual(view["terms"], ["Moon"])
        self.assertEqual(view["provider_requests"], 0)
        self.assertEqual(view["pages_outside_preview"], 13)
        self.assertEqual(len(view["article_preview"]), 4)
        self.assertEqual(sum(h["pages_left"] for h in view["by_host"]), 17)
        self.assertFalse(any(r["check_homepage"] or r["check_map_locations"] for r in view["by_host"]))
        self.assertFalse(self.calls)
        target = self.root / "next"
        code, _ = command("explore", *options, "--out", target)
        self.assertEqual(code, 0)
        self.assertEqual([u for u in self.calls if not u.endswith("robots.txt")],
                         [r["url"] for r in view["article_preview"]])
        self.assertEqual([r["url"] for r in load(target).audit["reads"][-4:]],
                         [r["url"] for r in view["article_preview"]])
        self.assertTrue(verify(self.out)["ok"])

    def test_saved_plan_separates_stopped_hosts_pending_feeds_and_new_publishers(self):
        self.files[HOME + "a.xml"] = FetchError("rate_limited", stop=True, delay=60)
        first = explore(load(self.base), PublisherPlan([HOST, OTHER], ["Moon"], 0, 0))
        export(first, self.out)
        self.calls.clear()
        code, view = command("plan", "--from", self.out, "--publisher", HOST, "--publisher", OTHER,
                             "--publisher", "new.test", "--read-pages", 1)
        self.assertEqual(code, 0)
        stopped, active, new = view["by_host"]
        self.assertTrue(stopped["stopped"])
        self.assertFalse(stopped["planned_feeds"])
        self.assertFalse(stopped["check_homepage"] or stopped["check_map_locations"])
        self.assertEqual(active["planned_feeds"], ["https://" + OTHER + "/c.xml"])
        self.assertTrue(active["check_map_locations"])
        self.assertTrue(new["check_homepage"] and new["check_map_locations"])
        self.assertEqual(urlsplit(view["article_preview"][0]["url"]).hostname, OTHER)
        self.assertFalse(self.calls)

    def test_search_files_reusable_without_repeating_provider_or_homepage(self):
        provider = []

        def fake(spec, timeout):
            provider.append(spec.url)
            return b'{"hits": [], "nbPages": 0}'

        def run(*args, **kwargs):
            return search(*args, **kwargs, fetcher=fake)

        with patch("wide_web_search.cli.search", side_effect=run):
            code, first = command("explore", "Moon", "--sources", "hn", "--budget", 1,
                                  "--publisher", HOST, "--read-pages", 1, "--map-files", 1,
                                  "--out", self.out)
        self.assertEqual(code, 0)
        self.assertEqual(len(provider), 1)
        self.assertTrue(verify(self.out / "providers")["ok"])
        self.assertFalse(load(self.out / "providers").results)
        self.assertTrue(verify(self.out)["ok"])
        self.assertEqual(first["exploration"]["by_host"][0]["maps_left"], 2)
        self.calls.clear()
        new = self.root / "continued"
        with patch("wide_web_search.cli.search", side_effect=AssertionError("unexpected provider")):
            code, detail = command("explore", "--from", self.out, "--publisher", HOST,
                                   "--read-pages", 10, "--out", new)
        self.assertEqual(code, 0)
        self.assertEqual(detail["exploration"]["new_urls"], 3)
        self.assertNotIn(HOME, self.calls)
        self.assertNotIn(HOME + "index.xml", self.calls)
        self.assertNotIn(HOME + "a.xml", self.calls)
        self.assertIn(HOME + "c.xml", self.calls)
        self.assertNotIn(first["reads"][0]["url"], self.calls)
        self.assertTrue(verify(new)["ok"])
        result = load(new)
        self.assertEqual(len(result.audit["explorations"]), 2)
        self.assertEqual(len(set(r["url"] for r in result.audit["reads"])), 9)
        self.assertEqual(result.audit["publisher_checks"][0]["pending"], [])
        self.assertEqual(result.audit["publisher_checks"][0]["continued"], [HOME + "c.xml"])
        self.assertFalse(detail["exploration"]["by_host"][0]["can_continue"])

    def test_one_failed_homepage_is_counted_once_across_both_discovery_methods(self):
        self.files[HOME] = FetchError("unavailable")
        doc = explore(load(self.base), PublisherPlan([HOST], ["Moon"], 0, 0))
        info = doc.audit["explorations"][0]["by_host"][0]
        self.assertEqual((info["content_requests"], info["publisher_checks"], info["headlines"]), (1, 1, 1))
        self.assertEqual(info["errors"], 1)
        self.calls.clear()
        explore(doc, PublisherPlan([HOST], ["Moon"], 0, 0))
        self.assertFalse(self.calls)

    def test_rate_limit_on_one_site_stops_all_its_remaining_routes(self):
        self.files[HOME + "a.xml"] = FetchError("rate_limited", stop=True, delay=120)
        doc = explore(load(self.base), PublisherPlan([HOST, OTHER], ["Moon"], 2, 2))
        self.assertEqual([u for u in self.calls if urlsplit(u).hostname == HOST],
                         [HOME + "robots.txt", HOME, HOME + "a.xml"])
        self.assertTrue(all(urlsplit(r["url"]).hostname == OTHER for r in doc.audit["reads"]))
        status = summary(doc)["exploration"]["by_host"][0]
        self.assertTrue(status["stopped"])
        self.assertFalse(status["can_continue"])
        self.assertGreater(status["pages_left"], 0)
        self.assertEqual(doc.audit["read_scope"]["deferred"], status["pages_left"])

    def test_json_status_separates_labels_from_real_excerpts(self):
        self.files[HOME + "moon-eclipse"] = b"<p>Different topic today.</p>"
        with patch("wide_web_search.cli.search", side_effect=AssertionError("unexpected provider")):
            code, info = command("explore", "--from", self.base, "--publisher", HOST, "--term", "eclipse",
                                 "--read-pages", 1, "--out", self.out)
        self.assertEqual(code, 0)
        self.assertEqual(info["exploration"]["by_host"][0]["pages_with_excerpts"], 0)
        self.assertEqual(info["reads"][0]["target_terms"], ["eclipse"])
        self.assertEqual(info["reads"][0]["matched_terms"], [])
        self.assertFalse(json.loads((self.out / "audit.json").read_text(encoding="utf-8"))["reads"][0]["excerpts"])

    def test_an_alternate_slug_can_be_the_only_exact_topic_match(self):
        self.files[HOME] = b"<p>No alternate links.</p>"
        self.files[HOME + "recent.xml"] = (
            f"<urlset><url><loc>{HOME}solar-eclipse</loc></url>"
            f"<url><loc>{HOME}moon-eclipse</loc></url></urlset>"
        ).encode()
        self.files[HOME + "solar-eclipse"] = b"<p>Solar eclipse.</p>"
        doc = explore(load(self.base), PublisherPlan([HOST], ["moon eclipse", "eclipse"], 2, 1))
        record = doc.audit["reads"][0]
        self.assertEqual(record["url"], HOME + "moon-eclipse")
        self.assertEqual(record["target_terms"], ["moon eclipse", "eclipse"])
        self.assertEqual(record["matched_terms"], ["eclipse"])

    def test_history_counts_each_request_path_once_and_preserves_the_first_passage(self):
        self.files[HOME] = b'<a href="/moon1#post">Moon</a><a href="/moon1#more">Moon report</a>'
        self.files[HOME + "moon1"] = b"<p>Moon report published in July.</p>"
        doc = explore(load(self.base), PublisherPlan([HOST], ["Moon", "April"], 0, 1))
        self.files[HOME + "moon1"] = b"<p>Moon report revised in August.</p>"
        after = explore(doc, PublisherPlan([HOST], ["MOON", "August"], 0, 1))
        data = summary(after)["exploration_coverage"]
        self.assertEqual(data["passes"], 2)
        self.assertEqual((data["with_excerpts"], data["without_excerpts"], data["quoted_pages"]), (2, 1, 1))
        moon, april, august = data["terms"]
        self.assertEqual(moon["excerpt_passes"], [1, 2])
        self.assertEqual((moon["passes"], moon["quoted_pages"]), (2, 1))
        self.assertEqual(august["excerpt_passes"], [2])
        self.assertNotIn("first_excerpt", april)
        self.assertIn("July", after.hits[moon["first_excerpt"]["hit_id"] - 1]["quote"])
        self.assertIn("August", after.hits[august["first_excerpt"]["hit_id"] - 1]["quote"])
        export(after, self.out)
        self.assertEqual(load(self.out).audit["exploration_coverage"], data)

    def test_nested_collections_preserve_each_passage_without_inheriting_the_last_input_terms(self):
        from tests.test_collections import PRIMARY, SECONDARY, joined, sample

        local = explore(load(self.base), PublisherPlan([HOST], ["Moon"], 2, 2))
        before = copy.deepcopy(local.audit["explorations"][0])
        pair = joined(sample(PRIMARY), local)
        nested = joined(sample(SECONDARY, name="New station"), pair)
        export(nested, self.out)
        doc = load(self.out)
        view = summary(doc)
        self.assertEqual(view["exploration_count"], 1)
        saved = view["exploration"]
        self.assertTrue(saved["imported"])
        self.assertEqual(saved["batches"], ["R3"])
        self.assertEqual(before, local.audit["explorations"][0])
        self.assertEqual(saved["new_urls"], before["new_urls"])
        for item in saved["term_checks"][0]["excerpts"]:
            hit = doc.hits[item["hit_id"] - 1]
            self.assertEqual(hit["batch"], "R3")
            self.assertEqual(hit["result_id"], item["result_id"])
            self.assertIn("Moon", hit["quote"])
        fresh = self.root / "after"
        code, info = command("explore", "--from", self.out, "--publisher", HOST, "--map-files", "0",
                             "--read-pages", "0", "--out", fresh)
        self.assertEqual(code, 0)
        self.assertEqual(info["exploration_count"], 2)
        self.assertIn("New station", info["exploration"]["terms"])
        self.assertNotIn("Moon", info["exploration"]["terms"])
        self.assertEqual(info["exploration"]["batches"][:3], ["R1", "R2", "R3"])
        self.assertEqual(load(fresh).audit["explorations"][0], saved)

    def test_rebuilt_reports_reject_misdirected_or_nonexistent_passage_links(self):
        original = explore(load(self.base), PublisherPlan([HOST], ["Moon"], 2, 2))
        for n, index in enumerate([0, 1, len(original.hits) + 1]):
            target = self.root / f"invalid-{n}"
            doc = copy.deepcopy(original)
            term = doc.audit["explorations"][0]["term_checks"][0]
            term["excerpts"][0]["hit_id"] = index
            export(doc, target)
            self.assertTrue(verify(target)["ok"])
            with self.assertRaisesRegex(ValueError, "publisher passage"):
                load(target)

    def test_from_manual_feed_inspects_missing_headlines_without_replaying_completed_feeds(self):
        from wide_web_search.feeds import read_feeds

        first = read_feeds(self.base, publishers=[HOST], terms=["Moon"])
        self.assertEqual(len(first.audit["feeds"]), 2)
        self.assertFalse(first.audit.get("headlines"))
        self.calls.clear()
        plan = PublisherPlan([HOST], ["Moon"], 0, 1)
        result = explore(first, plan)
        self.assertEqual(self.calls[:3], [HOME + "robots.txt", HOME, HOME + "c.xml"])
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(result.audit["explorations"][0]["by_host"][0]["headlines"], 1)
        self.assertEqual(len(result.audit["headlines"][0]["items"]), 5)
        self.calls.clear()
        explore(result, plan)
        self.assertNotIn(HOME, self.calls)
        self.assertFalse(any(url.endswith(".xml") for url in self.calls))

    def test_discovery_respects_any_prior_direct_feed_attempt_with_same_terms(self):
        from wide_web_search.feeds import read_feeds

        first = read_feeds(self.base, urls=[HOME + "a.xml"], terms=["Moon"])
        self.calls.clear()
        result = explore(first, PublisherPlan([HOST], ["MOON"], 0, 0))
        self.assertEqual(self.calls, [HOME + "robots.txt", HOME, HOME + "b.xml", HOME + "c.xml"])
        self.assertEqual(len(result.audit["feeds"]), 3)
        self.assertEqual(result.audit["publisher_checks"][0]["already_supplied"], [HOME + "a.xml"])
        self.assertFalse(result.audit["publisher_checks"][0]["pending"])

    def test_tracked_links_can_supply_a_lead_but_only_the_indexed_url_is_read(self):
        from wide_web_search.feeds import from_snapshots

        data = f"""<rss version="2.0"><channel><title>Reports</title>
        <item><title>New satellite</title><link>{HOME}topic?utm_source=feed</link></item>
        <item><title>New satellite</title><link>{HOME}skip?item=1</link></item>
        </channel></rss>""".encode()
        source = from_snapshots(load(self.base), [data], terms=["satellite"])
        self.files[HOME] = b"<body>Reports</body>"
        self.files[HOME + "topic"] = b"<p>The satellite was launched yesterday.</p>"
        result = explore(source, PublisherPlan([HOST], ["satellite"], 0, 3))
        self.assertEqual(self.calls, [HOME + "robots.txt", HOME, HOME + "topic"])
        check = result.audit["explorations"][0]["term_checks"][0]
        self.assertEqual((check["leads"], check["with_excerpt"]), (1, 1))
        self.assertEqual(result.audit["reads"][0]["discovery_channels"], ["feed"])

    def test_running_a_new_pass_does_not_rewrite_earlier_in_memory_evidence(self):
        previous = explore(load(self.base), PublisherPlan([HOST], ["Moon"], 1, 0))
        kept = copy.deepcopy(previous)
        result = explore(previous, PublisherPlan([HOST], ["Moon"], 3, 10))
        self.assertGreater(len(result.hits), len(previous.hits))
        self.assertEqual(previous, kept)

    def test_recovered_feed_names_its_change_without_rewriting_the_input_digest(self):
        feed = HOME + "a.xml"
        source = self.files[feed].replace(b"<rss ", b'<rss xmlns:p="urn:p"xmlns:q="urn:q" ')
        self.files[feed] = source
        doc = explore(load(self.base), PublisherPlan([HOST], ["Moon"], 0, 0))
        self.assertEqual(doc.audit["feeds"][0]["namespace_spaces"], 1)
        self.assertEqual(doc.audit["feeds"][0]["sha256"], hashlib.sha256(source).hexdigest())
        self.assertTrue(any(g["code"] == "feed_recovered" for g in doc.audit["gaps"]))
        export(doc, self.out)
        self.assertIn("补了 1 个空格", (self.out / "report.md").read_text(encoding="utf-8"))
        restored = load(self.out)
        self.assertEqual(restored.audit["feeds"][0]["namespace_spaces"], 1)

    def test_one_slot_across_multiple_hosts_rotates_with_each_continuation(self):
        current = load(self.base)
        selected = []
        plan = PublisherPlan([HOST, OTHER], ["Moon"], 1, 1)
        for turn in range(6):
            self.calls.clear()
            current = explore(current, plan)
            row = current.audit["explorations"][-1]
            self.assertLessEqual(len(self.calls), plan.preview()["request_bound"])
            self.assertEqual(sum(h["content_requests"] + h["policy_checked"] for h in row["by_host"]),
                             len(self.calls))
            selected.append(current.audit["reads"][-1]["url"])
            self.assertEqual(len(set(selected)), turn + 1)
            if turn:
                self.assertNotEqual(urlsplit(selected[-2]).hostname, urlsplit(selected[-1]).hostname)
        self.assertEqual(len(current.audit["sitemaps"]), 6)
        self.assertEqual(len(current.audit["feeds"]), 6)
        for host in (HOST, OTHER):
            self.assertEqual(sum(urlsplit(u).hostname == host for u in selected), 3)
            self.assertEqual(sum(urlsplit(r["url"]).hostname == host for r in current.audit["sitemaps"]), 3)

    def test_all_work_finished_rerun_issues_zero_requests(self):
        current = load(self.base)
        plan = PublisherPlan([HOST], ["Moon"], 3, 20)
        for _ in range(2):
            current = explore(current, plan)
        self.calls.clear()
        updated = explore(current, plan)
        self.assertFalse(self.calls)
        self.assertEqual(len(updated.audit["reads"]), 9)
        check = updated.audit["explorations"][-1]
        self.assertEqual(check["new_observations"], 0)
        self.assertEqual(check["new_urls"], 0)
        self.assertFalse(check["by_host"][0]["can_continue"])
        self.assertEqual(check["by_host"][0]["next_step"], "queue_empty")
        self.assertEqual(check["term_checks"][0]["leads"], 0)

    def test_budget_and_storage_stops_do_not_suggest_repeating_the_same_options(self):
        self.files[HOME] = b'<main><a href="/moon1">Moon news</a></main>'
        doc = explore(load(self.base), PublisherPlan([HOST], ["Moon"], 0, 0))
        host = doc.audit["explorations"][-1]["by_host"][0]
        self.assertTrue(host["can_continue"])
        self.assertEqual(host["next_step"], "stage_disabled")
        self.assertFalse(host["map_locations_checked"])
        self.calls.clear()
        with patch("wide_web_search.explore.MAX_LINES", 3):
            again = explore(doc, PublisherPlan([HOST], ["Moon"], 0, 4))
        self.assertFalse(self.calls)
        run = again.audit["explorations"][-1]
        self.assertEqual(run["space_left"], 2)
        self.assertFalse(run["by_host"][0]["can_continue"])
        self.assertEqual(run["by_host"][0]["next_step"], "storage_limit")

    def test_limits_zero_preserve_matching_paths_for_a_later_pass(self):
        plan = PublisherPlan([HOST], ["MOON"], 0, 0)
        current = explore(load(self.base), plan)
        self.assertEqual(len(self.calls), 4)
        self.assertFalse(current.audit["reads"])
        self.assertFalse(current.audit.get("sitemap_checks"))
        links = current.audit["explorations"][0]["term_checks"][0]
        self.assertEqual((links["leads"], links["unopened"], links["with_excerpt"]), (6, 6, 0))
        self.calls.clear()
        again = explore(current, PublisherPlan([HOST], ["moon"], 2, 2))
        self.assertNotIn(HOME, self.calls)
        self.assertIn(HOME + "recent.xml", self.calls)
        self.assertEqual(again.audit["explorations"][-1]["by_host"][0]["reads"], 2)

    def test_a_term_can_be_in_text_without_a_retained_quote_or_preview(self):
        terms = ["Moon", "heliometer", "equatorial", "April", "trajectory"]
        page = "".join("<p>" + t + " observation.</p>" for t in terms).encode()
        self.files[HOME] = b'<a href="/moon1">Moon record</a>'
        self.files[HOME + "moon1"] = page
        result = explore(load(self.base), PublisherPlan([HOST], terms, 0, 1))
        checks = result.audit["explorations"][-1]["term_checks"]
        self.assertEqual(sum(r["leads"] for r in checks), 1)
        self.assertEqual(sum(r["targeted"] for r in checks), 1)
        self.assertEqual(sum(r["in_text"] for r in checks), 5)
        self.assertEqual(sum(r["with_excerpt"] for r in checks), 3)
        self.assertEqual(sum(r["outside_excerpts"] for r in checks), 2)
        for row in checks:
            actual = [
                {"result_id": hit["result_id"], "hit_id": hit["id"]}
                for hit in result.hits if row["term"] in hit.get("quote", "")
            ]
            self.assertEqual(row["excerpts"], actual)

    def test_a_saved_host_list_never_grants_new_request_scope(self):
        first = explore(load(self.base), PublisherPlan([HOST, OTHER], ["Moon"], 2, 1))
        export(first, self.out)
        self.calls.clear()
        second = self.root / "narrow"
        code, view = command("explore", "--from", self.out, "--publisher", OTHER, "--out", second)
        self.assertEqual(code, 0)
        self.assertEqual(view["exploration"]["terms"], ["Moon"])
        self.assertEqual([r["host"] for r in view["exploration"]["by_host"]], [OTHER])
        self.assertTrue(self.calls)
        self.assertEqual({urlsplit(u).hostname for u in self.calls}, {OTHER})

    def test_provider_only_and_broken_inputs_have_no_publisher_side_effects(self):
        with patch("wide_web_search.cli.search") as live:
            for args in (
                ["plan", "Moon", "--term", "Moon"],
                ["plan", "--from", self.base],
                ["plan", "--from", self.base, "--publisher", HOST, "--budget", "5"],
                ["explore", "--from", self.base, "--publisher", HOST, "--budget", "2"],
                ["explore", "--from", self.base, "--publisher", HOST, "Moon"],
                ["explore", "Moon", "--publisher", HOST, "--out", self.base],
            ):
                self.assertEqual(command(*args)[0], 2, args)
            (self.base / "audit.json").write_text("{}", encoding="utf-8")
            code, _ = command("explore", "--from", self.base, "--publisher", HOST, "--out", self.out)
            self.assertEqual(code, 2)
            self.assertFalse(live.called)
        self.assertFalse(self.calls)
        self.assertFalse(self.out.exists())

    def test_specific_articles_will_not_restart_a_stopped_site(self):
        self.files[HOME + "a.xml"] = FetchError("rate_limited", stop=True, delay=120)
        first = explore(load(self.base), PublisherPlan([HOST], ["Moon"]))
        self.calls.clear()
        updated = explore(first, PublisherPlan([HOST], ["Moon"]))
        self.assertFalse(self.calls)
        self.assertTrue(updated.audit["explorations"][-1]["by_host"][0]["stopped"])
        self.assertGreater(updated.audit["read_scope"]["deferred"], 0)
