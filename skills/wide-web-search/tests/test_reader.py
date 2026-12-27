"""Controlled, offline checks for the optional publisher reader."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wide_web_search.demo import demo
from wide_web_search.exchange import load
from wide_web_search.reader import (
    Article,
    allowed_path,
    public_dns,
    read_pages,
    trusted_host,
    wildcard,
)
from wide_web_search.render import export
from wide_web_search.transport import FetchError, publisher_restricts_excerpts

MOCK_PAGE = b"""<html><head><title>Station report</title>
<meta property="article:published_time" content="2026-04-09T12:00:00Z"></head>
<body><nav>Weather station click menu</nav>
<main><h1>Measurements</h1><p>Weather station data from a public report on Thursday.</p>
<script>Weather station forbidden marker</script><p>Some text on an unrelated topic near the end.</p>
<p>Weather station data from a public report on Thursday.</p></main></body></html>"""
RULES = b"User-agent: *\nAllow: /\n"


class ArticleTests(unittest.TestCase):
    def test_sanitized_extraction(self):
        article = Article()
        article.feed(MOCK_PAGE.decode())
        hits = article.passages(["weather station"])
        self.assertEqual(len(hits), 1)
        self.assertIn("Measurements", hits[0][-1])
        self.assertEqual(hits[0][-2], "Weather station data from a public report on Thursday.")
        self.assertEqual(article.published, "2026-04-09")
        self.assertEqual(article.title, "Station report")

    def test_readable_excerpt_keeps_search_term(self):
        text = "A few more words. " * 100 + "Moon mission " + "has ended. " * 100
        a = Article()
        a.feed("<p>" + text + "</p>")
        quote = a.passages(["moon"])[0][2]
        self.assertIn("Moon", quote)
        self.assertIn(quote, text)
        self.assertLessEqual(len(quote), 300)

    def test_walls_and_robots(self):
        for html in (
            '<meta name="robots" content="nosnippet">',
            '<meta name="robots" content="noai">',
            '<meta name="robots" content="max-snippet:20">',
            '<input type="password">',
        ):
            article = Article()
            article.feed(html)
            with self.assertRaises(FetchError):
                article.passages(["Moon"])
        self.assertTrue(publisher_restricts_excerpts("noindex, noarchive"))
        self.assertFalse(publisher_restricts_excerpts("all"))

    def test_exact_hosts_only(self):
        allowed = {"example.org"}
        for url in (
            "http://example.org/",
            "https://news.example.org/",
            "https://example.org.evil.org/",
            "https://127.0.0.1/",
            "https://example.org:8443/file",
            "https://example.org/a.pdf",
            "https://example.org/a?token=unknown",
            "https://x@example.org/",
        ):
            self.assertEqual(allowed_path(url, allowed), "")
        self.assertEqual(
            allowed_path("https://example.org/a#ref", allowed), "https://example.org/a"
        )
        for host in (
            "localhost",
            "127.0.0.1",
            "::1",
            "user:pass@foo.bar",
            "https://foo.bar",
            "1.1.1.1",
        ):
            with self.assertRaises(ValueError):
                trusted_host(host)

    def test_address_policy_rejects_mixed_resolution(self):
        results = [
            (None, None, None, None, ("1.1.1.1", 443)),
            (None, None, None, None, ("127.0.0.1", 443)),
        ]
        with (
            patch("wide_web_search.reader.socket.getaddrinfo", return_value=results),
            self.assertRaisesRegex(FetchError, "non_public"),
        ):
            public_dns("example.org")
        with (
            patch("wide_web_search.reader.socket.getaddrinfo", side_effect=OSError),
            self.assertRaisesRegex(FetchError, "dns_unavailable"),
        ):
            public_dns("example.org")

    def test_robot_rules(self):
        for pattern, path, expected in (
            ("/a/", "/a/1", True),
            ("/private/*/", "/public/1/", False),
            ("/*.html$", "/a.html", True),
            ("/*.html$", "/a.html/page", False),
            ("/a*b*c", "/adzb-c", True),
            ("/a*b*c", "/acb", False),
            ("/news$", "/news/2025", False),
            ("/news$", "/news", True),
        ):
            self.assertEqual(wildcard(pattern, path), expected)


class Reading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "base"
        export(demo(), self.path)
        for name in ("public_dns", "time.sleep"):
            fake = patch("wide_web_search.reader." + name)
            fake.start()
            self.addCleanup(fake.stop)

    def test_excerpts_augment_existing_record(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]) as get:
            doc = read_pages(self.path, ["example.org"], terms=["weather"])
        self.assertEqual(get.call_count, 2)
        self.assertTrue(get.call_args_list[0].args[0].url.endswith("/robots.txt"))
        self.assertEqual(get.call_args_list[1].args[0].url, "https://example.org/wind")
        self.assertEqual(doc.audit["reads"][0]["status"], "read")
        self.assertEqual(len(doc.results), 2)
        self.assertEqual(doc.audit["counts"]["excerpts"], 1)
        self.assertEqual(doc.hits[-1]["date_kind"], "published")
        self.assertEqual(len(load(self.path).hits), 3)
        export(doc, self.root / "after")
        with self.assertRaisesRegex(ValueError, "no unread"):
            read_pages(self.root / "after", ["example.org"], terms=["weather"])

    def test_unmatched_never_brings_unrelated_html(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]):
            doc = read_pages(self.path, ["example.org"], terms=["absent term"])
        self.assertEqual(doc.audit["reads"][0]["status"], "no_matching_text")
        self.assertEqual(doc.audit["counts"]["excerpts"], 0)

    def test_denied_and_slow_hosts_stop_before_page(self):
        for rules, reason in (
            (b"User-agent: *\nDisallow: /w*nd", "robots_denied"),
            (b"User-agent: *\nCrawl-delay: 20", "publisher_crawl_delay"),
            (FetchError("rate_limited", stop=True), "host_stopped/rate_limited"),
        ):
            with patch("wide_web_search.reader.fetch", side_effect=[rules]) as get:
                doc = read_pages(self.path, ["example.org"], terms=["weather"])
            self.assertEqual(get.call_count, 1)
            self.assertEqual(doc.audit["reads"][0]["reason"], reason)
            self.assertIn("read_incomplete", [row["code"] for row in doc.audit["gaps"]])

    def test_404_robots_and_limit(self):
        with patch("wide_web_search.reader.fetch", side_effect=[FetchError("http_404"), MOCK_PAGE]):
            doc = read_pages(self.path, ["example.org", "example.net"], limit=1, terms=["weather"])
        self.assertEqual(doc.audit["read_scope"]["pending"], 1)
        self.assertIn("unread_pages", [row["code"] for row in doc.audit["gaps"]])

    def test_unlisted_host_never_contacted(self):
        with patch("wide_web_search.reader.fetch") as get, self.assertRaises(ValueError):
            read_pages(self.path, ["example.info"])
        get.assert_not_called()
