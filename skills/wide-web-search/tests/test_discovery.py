import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_feeds import command
from tests.test_reader import RULES
from tests.test_syndication import ATOM, RSS
from wide_web_search.combine import combine
from wide_web_search.demo import demo, update_demo
from wide_web_search.exchange import load
from wide_web_search.feed_discovery import FeedLinks
from wide_web_search.feed_index import item_page
from wide_web_search.feeds import read_feeds
from wide_web_search.render import export
from wide_web_search.transport import FetchError

HOST = "example.org"
HOME = "https://" + HOST + "/"
BODY = b"""<html>
<head>
 <link rel="alternate" type="application/rss+xml" href="/news/">
 <link type="application/feed+json" rel="alternate" href="https://other.example.org/feed.json">
 <link rel="alternate" type="application/atom+xml" href="/news/">
</head>
<body>
 <a href="/articles">Articles</a><a href="/news/list.rdf">RSS</a>
 <a href="legacy/feed.xml">Old feed</a><a href="/feed/?session=private">Private</a>
 <a href="/feed/delete">Unrelated</a><a href="/feed.xml" rel="nofollow">Do not follow</a>
 <a href="http://example.org/public/feed.xml">Insecure</a>
 <script>document.write('<a href="/hidden/feed.json">Ignore this</a>')</script>
 <template><a href="/other/feed.json">Template</a></template>
</body></html>"""


def parse(text):
    page = FeedLinks(HOME)
    page.feed(text)
    page.close()
    return page.candidates()


class Discovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "before"
        self.out = self.root / "after"
        export(demo(), self.base)
        for name in ("public_dns", "time.sleep"):
            mock = patch("wide_web_search.reader." + name)
            mock.start()
            self.addCleanup(mock.stop)

    def test_declared_legacy_homepages_and_feed_titles(self):
        for meta in ('<meta charset="gbk">',
                     '<meta http-equiv="Content-Type" content="text/html; charset=gb2312">'):
            home = (meta + '<a href="/news/feed.xml">月球探测</a>').encode("gbk")
            rss = ('<?xml version="1.0" encoding="GBK"?><rss><channel><item>'
                   '<title>嫦娥六号</title><link>https://example.org/a</link>'
                   '</item></channel></rss>').encode("gbk")
            with patch("wide_web_search.reader.fetch", side_effect=[RULES, home, rss]):
                doc = read_feeds(self.base, publishers=[HOST], terms=["嫦娥"])
            self.assertEqual(doc.audit["publisher_checks"][0]["encoding"], "gb18030")
            self.assertEqual(doc.audit["feeds"][0]["encoding"], "gb18030")
            self.assertEqual(doc.hits[-1]["title"], "嫦娥六号")

    def test_follow_only_same_host_advertisements_within_the_read_budget(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, BODY, RSS, ATOM]) as get:
            code, result = command(
                "feeds", self.base, "--publisher", HOST, "--all-entries", "--out", self.out,
            )
        self.assertEqual(code, 0)
        self.assertEqual([c.args[0].url for c in get.call_args_list], [
            HOME + "robots.txt", HOME, HOME + "news/", HOME + "news/list.rdf",
        ])
        self.assertTrue(get.call_args_list[1].kwargs["discovery"])
        self.assertFalse(get.call_args_list[2].kwargs["discovery"])
        log = result["publisher_checks"][0]
        self.assertEqual(log["selected"], [HOME + "news/", HOME + "news/list.rdf"])
        self.assertEqual(log["pending"], [HOME + "legacy/feed.xml"])
        self.assertEqual(log["excluded"], 4)
        self.assertEqual([r["input"] for r in result["feeds"]], ["publisher", "publisher"])
        self.assertNotIn("session=private", json.dumps(result))
        self.assertEqual(item_page(load(self.out))["publishers"], [log])

    def test_priority_for_alternate_and_rss_link_with_explicit_base(self):
        links, rest = parse("""
         <base href="/releases/">
         <a href="alerts.rss">Headlines</a>
         <link rel="ALTERNATE" type="application/atom+xml; charset=UTF-8" href="../articles">
         <a href="../articles">Articles</a><a href="/feed/">Feed</a>
        """)
        self.assertEqual(links, [HOME + "articles", HOME + "releases/alerts.rss", HOME + "feed/"])
        self.assertEqual(rest, 0)
        self.assertEqual(parse('<base href="https://other.org/"><a href="feed.xml">')[0], [])

    def test_homepage_with_no_feed_or_restricted_links_leaves_a_gap(self):
        for home, status in [
            (b"<p>No feed</p>", "none"),
            (b'<meta name="robots" content="nofollow">' + BODY, "error"),
            (b'<meta name="robots" content="noindex">' + BODY, "error"),
            (b'<input type="password">' + BODY, "error"),
            (b"\xff", "error"),
        ]:
            with patch("wide_web_search.reader.fetch", side_effect=[RULES, home]) as get:
                report = read_feeds(self.base, publishers=[HOST])
            self.assertEqual(get.call_count, 2)
            self.assertEqual(report.audit["publisher_checks"][0]["status"], status)
            self.assertIn("publisher_missing", {g["code"] for g in report.audit["gaps"]})
            self.assertFalse(report.audit["feeds"])
            self.assertEqual(report.hits, load(self.base).hits)

    def test_explicit_and_discovered_feeds_are_deduplicated(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, BODY, ATOM, RSS, RSS]) as get:
            report = read_feeds(self.base, publishers=[HOST], urls=[HOME + "news/"])
        self.assertEqual(get.call_count, 5)
        info = report.audit["publisher_checks"][0]
        self.assertEqual(info["already_supplied"], [HOME + "news/"])
        self.assertEqual(info["selected"], [HOME + "news/list.rdf", HOME + "legacy/feed.xml"])
        self.assertEqual(info["pending"], [])

    def test_multiple_publishers_get_a_turn_before_second_feeds(self):
        two = "https://two.example.org/"
        with patch("wide_web_search.reader.fetch",
                   side_effect=[RULES, BODY, RULES, BODY, RSS, RSS, ATOM, ATOM]) as get:
            report = read_feeds(self.base, publishers=[HOST, "two.example.org"])
        self.assertEqual([c.args[0].url for c in get.call_args_list[4:]], [
            HOME + "news/", two + "news/", HOME + "news/list.rdf", two + "news/list.rdf",
        ])
        self.assertEqual(len(report.audit["feeds"]), 4)

    def test_stop_on_a_homepage_is_preserved_in_a_saved_report(self):
        slow = FetchError("rate_limited", stop=True, delay=80)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, slow]) as get:
            report = read_feeds(self.base, publishers=[HOST], urls=[HOME + "explicit.rss"])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(report.audit["publisher_checks"][0]["retry_after_seconds"], 80)
        self.assertEqual(report.audit["feeds"][0]["reason"], "host_stopped")
        export(report, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("stopped")):
            repeated = read_feeds(self.out, publishers=[HOST])
        self.assertEqual(repeated.audit["publisher_checks"][-1]["reason"], "host_stopped")

    def test_origin_survives_combination_even_without_a_successful_feed(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Only links</p>"]):
            report = read_feeds(self.base, publishers=[HOST])
        other = self.root / "second"
        export(update_demo(), other)
        export(report, self.out)
        combined = combine([other, self.out])
        self.assertEqual(combined.audit["publisher_checks"][0]["batch"], "R2")
        self.assertEqual(item_page(combined)["items"], [])

    def test_invalid_requests_never_start_network_access(self):
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("request")):
            for hosts in ([HOST, HOST.upper()], ["https://example.org"], ["localhost"],
                          [str(i) + ".example.org" for i in range(5)]):
                with self.assertRaises(ValueError):
                    read_feeds(self.base, publishers=hosts)

    def test_long_list_reports_the_number_of_missing_candidates(self):
        links, missing = parse("".join(f'<a href="/n/{i}/feed.xml">A</a>' for i in range(40)))
        self.assertEqual(len(links), 24)
        self.assertEqual(missing, 16)
