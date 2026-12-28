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

    def test_short_heading_list_and_table_cells_keep_separate_values(self):
        article = Article()
        article.feed(
            "<main><h2>2024年6月25日</h2><ul><li>CE-6</li></ul>"
            "<table><tr><th>质量</th><td><p>1935.3</p></td><td>克</td></tr>"
            "<tr><td>19</td><td>35.3</td></tr><tr><td>1</td><td>935.3</td></tr></table></main>"
        )
        rows = article.passages(["2024-06-25", "CE-6", "1935.3"])
        self.assertEqual(len(rows), 3)
        locations = {item[2]: item[3] for item in rows}
        self.assertIn("heading", locations["2024年6月25日"])
        self.assertIn("paragraph", locations["CE-6"])
        self.assertIn("table row", locations["质量\t1935.3\t克"])
        self.assertFalse(any(text == "1935.3" for text in locations))

    def test_lead_outside_main_is_not_lost(self):
        article = Article()
        article.feed(
            "<p>Correction</p><main><p>The main article contains no other reference.</p></main>"
            "<footer>Errata</footer>"
        )
        hits = article.passages(["correction", "errata"])
        self.assertEqual([row[2] for row in hits], ["Correction"])

    def test_hidden_text_is_skipped_without_hiding_the_rest_of_the_page(self):
        article = Article()
        article.feed(
            '<main><div hidden><div>sample</div>sample</div>'
            '<span style="display: none">sample</span>'
            '<p aria-hidden="true">sample</p><input hidden>'
            '<p>sample available</p></main>'
        )
        self.assertEqual([row[2] for row in article.passages(["sample"])], ["sample available"])

    def test_main_text_wins_when_a_heading_or_summary_repeats_it(self):
        article = Article()
        article.feed("<p>Sample</p><main><h2>Measurements</h2><p>Sample</p></main>")
        hits = article.passages(["sample"])
        self.assertEqual(len(hits), 1)
        self.assertIn("Measurements", hits[0][3])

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


    def test_continuation_moves_past_empty_results_even_when_terms_are_reordered(self):
        hosts = ["example.org", "example.net"]
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]):
            first = read_pages(self.path, hosts, terms=["ocean", "absent"], limit=1)
        self.assertEqual(first.audit["reads"][0]["status"], "no_matching_text")
        self.assertEqual(first.audit["read_scope"]["pending"], 1)
        export(first, self.root / "first")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Ocean</p>"]) as get:
            second = read_pages(self.root / "first", hosts, terms=["ABSENT", "ocean"], limit=1)
        pages = [item["url"] for item in second.audit["reads"]]
        self.assertEqual(len(set(pages)), 2)
        self.assertEqual(get.call_args_list[1].args[0].url, pages[-1])
        self.assertEqual(second.audit["reads"][-1]["status"], "read")
        self.assertEqual(second.audit["read_scope"]["pending"], 0)
        export(second, self.root / "second")
        with patch("wide_web_search.reader.fetch") as get, self.assertRaisesRegex(ValueError, "no unread"):
            read_pages(self.root / "second", hosts, terms=["ocean", "absent"])
        get.assert_not_called()

    def test_a_failed_page_does_not_consume_the_next_batch(self):
        hosts = ["example.org", "example.net"]
        error = FetchError("timeout", retryable=True)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, error]):
            first = read_pages(self.path, hosts, terms=["weather"], limit=1)
        export(first, self.root / "first")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]):
            second = read_pages(self.root / "first", hosts, terms=["weather"], limit=1)
        rows = second.audit["reads"]
        self.assertEqual([row["status"] for row in rows], ["error", "read"])
        self.assertNotEqual(rows[0]["url"], rows[1]["url"])
        self.assertIn("read_incomplete", {gap["code"] for gap in second.audit["gaps"]})

    def test_declared_chinese_text_is_quoted_without_guessing_undeclared_bytes(self):
        body = "<p>月球探测的原始数据。</p>".encode("gb18030")
        page = b'<meta charset="gb2312">' + body
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, page]):
            doc = read_pages(self.path, ["example.org"], terms=["月球"])
        self.assertEqual(doc.audit["reads"][0]["encoding"], "gb18030")
        self.assertEqual(doc.hits[-1]["quote"], "月球探测的原始数据。")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, body * 5]):
            doc = read_pages(self.path, ["example.org"], terms=["月球"])
        self.assertEqual(doc.audit["reads"][0]["reason"], "unsupported_encoding")

    def test_a_new_term_allows_a_focused_read(self):
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]):
            first = read_pages(self.path, ["example.org"], terms=["absent"])
        export(first, self.root / "first")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]):
            later = read_pages(self.root / "first", ["example.org"], terms=["weather"])
        self.assertEqual(later.audit["reads"][-1]["status"], "read")

    def test_three_slots_leave_an_auditable_list_of_additional_matches(self):
        terms = ["wind", "pressure", "tide", "rain", "fog"]
        data = "".join("<p>" + t + "</p>" for t in terms).encode()
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, data]):
            doc = read_pages(self.path, ["example.org"], terms=terms)
        item = doc.audit["reads"][0]
        self.assertEqual(item["matched_paragraphs"], 5)
        self.assertEqual(item["omitted_paragraphs"], 2)
        self.assertEqual(item["excerpts"], 3)
        self.assertEqual(item["matched_terms"], terms)
        self.assertEqual(item["unquoted_terms"], ["rain", "fog"])
        self.assertIn("excerpt_limit", {gap["code"] for gap in doc.audit["gaps"]})
        export(doc, self.root / "checked")
        self.assertEqual(load(self.root / "checked").audit["reads"], doc.audit["reads"])

    def test_host_stop_is_retained_for_unvisited_pages_and_other_hosts_can_progress(self):
        from wide_web_search.exchange import merge

        extra = self.root / "extra.jsonl"
        extra.write_text('{"url":"https://example.org/other","title":"Another page"}\n', encoding="utf-8")
        export(merge(self.path, [extra]), self.root / "extra")
        stop = FetchError("rate_limited", stop=True, delay=120)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, stop]):
            first = read_pages(self.root / "extra", ["example.org"], terms=["wind"], limit=1)
        scope = first.audit["read_scope"]
        self.assertEqual((scope["attempted"], scope["pending"], scope["deferred"]), (1, 0, 1))
        self.assertEqual(scope["stopped_hosts"], ["example.org"])
        self.assertEqual(first.audit["reads"][0]["retry_after_seconds"], 120)
        self.assertIn("deferred_pages", {gap["code"] for gap in first.audit["gaps"]})
        export(first, self.root / "first")
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, MOCK_PAGE]) as get:
            second = read_pages(self.root / "first", ["example.org", "example.net"], terms=["weather"])
        self.assertEqual(get.call_count, 2)
        self.assertTrue(all(c.args[0].url.startswith("https://example.net/") for c in get.call_args_list))
        self.assertEqual(second.audit["read_scope"]["pending"], 0)
        self.assertEqual(second.audit["read_scope"]["deferred"], 2)
