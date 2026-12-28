"""Offline tests of XML, text and gzip sitemap inputs with no publisher requests."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_feeds import command
from tests.test_reader import RULES
from wide_web_search.combine import combine
from wide_web_search.demo import demo, sitemap_demo, update_demo
from wide_web_search.details import phrase
from wide_web_search.exchange import load
from wide_web_search.integrity import verify
from wide_web_search.mentions import mentions
from wide_web_search.reader import read_pages
from wide_web_search.render import export
from wide_web_search.sitemap_index import item_page
from wide_web_search.sitemap_parser import scan_map
from wide_web_search.sitemaps import read_sitemaps
from wide_web_search.summary import page, summary
from wide_web_search.transport import FetchError
from wide_web_search.urls import allowed_map, allowed_path

PAGE = "https://example.org/sitemap.xml"
NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
NEWS = 'xmlns:n="http://www.google.com/schemas/sitemap-news/0.9"'
IMAGE = 'xmlns:i="http://www.google.com/schemas/sitemap-image/1.1"'


def scan(data, *terms, limit=500):
    terms = terms or ("Moon",)
    return scan_map(
        data.encode() if isinstance(data, str) else data, PAGE,
        {term: phrase(term) for term in terms}, max_matches=limit,
    )


def urlset(*paths):
    return "<urlset>" + "".join(
        f"<url><loc>https://example.org/{path}</loc></url>" for path in paths
    ) + "</urlset>"


class SitemapParserTests(unittest.TestCase):
    def test_keyword_at_the_end_of_a_long_caption_keeps_its_offset(self):
        title = "Season " * 300_000 + "Moon"
        row = scan(
            f'<urlset {IMAGE}><url><loc>https://example.org/a</loc><i:image>'
            f'<i:caption>{title}</i:caption></i:image></url></urlset>'
        )["items"][0]
        self.assertEqual(row["length"], len(title))
        self.assertEqual(title[row["start"]:row["start"] + len(row["title"])], row["title"])
        self.assertTrue(row["title"].endswith("Moon"))

    def test_real_slug_and_longer_word_in_another_path(self):
        got = scan(urlset("new/Moon-landing", "moonlight", "moon_rock", "satellite-1935.32"),
                   "Moon", "moon landing", "1935.3")
        self.assertEqual(got["format"], "urlset")
        self.assertEqual((got["entries"], got["examined"], got["matches"]), (4, 4, 2))
        self.assertEqual([x["rank"] for x in got["items"]], [1, 3])
        first = got["items"][0]
        self.assertEqual(set(first["matched"]), {"Moon", "moon landing"})
        self.assertEqual(first["other_labels"][0]["field"], "slug")

    def test_identifier_inside_a_slug_keeps_its_internal_dash(self):
        paths = [
            "history-sts-109-returns", "signals_voyager-1_now", "space/sts%E2%80%91109-post",
            "history-sts-1092-returns", "mission_sts-109A_a", "news-sts-109.1-revision",
            "flights/STS/109", "voyager-11", "news-sts-109-2-history", "news-tsts-109-story",
            "sci-2023-07-19-report", "launch_STS-109_7", "news-sts_109-story",
        ]
        got = scan(urlset(*paths), "STS-109", "Voyager-1", "sci-2023")
        self.assertEqual([x["rank"] for x in got["items"]], [1, 2, 3])
        self.assertEqual(got["items"][0]["field"], "slug_code")
        self.assertEqual(got["items"][0]["title"], "history sts-109 returns")
        self.assertEqual(got["matched_positions"], {"STS-109": 2, "Voyager-1": 1})

    def test_percent_encoded_paths_are_decoded_once_for_matching_only(self):
        paths = ["%E6%9C%88%E7%90%83/%E8%83%8C%E9%9D%A2", "%25E6%259C%2588", "月球计划"]
        got = scan(urlset(*paths), "月球")
        self.assertEqual(got["candidate_urls"], 2)
        self.assertEqual(got["items"][0]["url"], "https://example.org/" + paths[0])
        self.assertIn("月球", got["items"][0]["title"])

    def test_news_title_image_caption_and_metadata_have_separate_meanings(self):
        data = f"""<urlset {NS} {NEWS} {IMAGE}>
          <url><loc>https://example.org/post/1</loc><lastmod>2025-01-04</lastmod>
           <n:news><n:title>Moon &amp; Sun</n:title><n:publication_date>2023-03-01T12:01:30Z</n:publication_date></n:news>
           <i:image><i:loc>https://static.example.org/moon.jpg</i:loc><i:caption>Orbit study</i:caption></i:image>
          </url>
          <url><loc>https://example.org/second</loc><lastmod>2023-02-29</lastmod>
           <i:image><i:loc>https://static.example.org/moon.jpg</i:loc></i:image></url>
        </urlset>"""
        got = scan(data, "Moon", "Orbit")
        self.assertEqual(got["matches"], 1)
        self.assertEqual(got["warnings"], {"invalid_lastmod": 1})
        row = got["items"][0]
        self.assertEqual(row["field"], "news_title")
        self.assertEqual(row["title"], "Moon & Sun")
        self.assertEqual(row["lastmod"], "2025-01-04")
        self.assertEqual(row["news_published"], "2023-03-01T12:01:30Z")
        self.assertEqual(row["other_labels"][0]["field"], "image_caption")
        self.assertNotIn("published", row)
        self.assertEqual(scan(data, "2025-01-04")["matches"], 0)

    def test_unzoned_publisher_timestamp_keeps_its_spelling(self):
        head = "<urlset><url><loc>https://example.org/moon</loc>"
        tail = "</url></urlset>"
        for timestamp in ["2023-04-17 10:04:48", "2023-04-17T10:04:48.300"]:
            row = scan(head + "<lastmod>" + timestamp + "</lastmod>" + tail)["items"][0]
            self.assertEqual(row["lastmod"], timestamp)
            self.assertTrue(row["lastmod_local"])
        for timestamp in ["2024-02-29", "2023-04-17T10:04:48+02:00"]:
            row = scan(head + "<lastmod>" + timestamp + "</lastmod>" + tail)["items"][0]
            self.assertNotIn("lastmod_local", row)
        for timestamp in ["2023-02-29", "2023-04-17T25:00:00", "2023-04-17T11:00:00+00:75"]:
            self.assertNotIn("lastmod", scan(head + "<lastmod>" + timestamp + "</lastmod>" + tail)["items"][0])

    def test_a_plain_text_list_may_be_gzipped_and_contain_blank_lines(self):
        body = "\ufeffhttps://example.org/moon\r\n\nhttps://example.org/火星\rhttps://example.org/stars"
        got = scan(gzip.compress(body.encode()), "月球", "火星", "Moon")
        self.assertEqual((got["format"], got["entries"], got["matches"]), ("text", 3, 2))
        self.assertTrue(got["gzip"])
        self.assertEqual(got["items"][1]["rank"], 2)

    def test_children_have_a_separate_queue_and_never_become_search_results(self):
        links = [
            "https://example.org/moon.xml.gz", "https://example.org/moon.xml.gz",
            "https://sub.example.org/moon.xml", PAGE, "http://example.org/m.xml",
            "https://example.org/m.xml?private=1", "https://example.org/news.xml#x",
        ]
        doc = f"<sitemapindex {NS}>" + "".join(
            "<sitemap><loc>" + link + "</loc></sitemap>" for link in links
        ) + "</sitemapindex>"
        got = scan(doc)
        self.assertEqual(got["matches"], 0)
        self.assertEqual(got["child_urls"], 1)
        self.assertEqual([r["status"] for r in got["children"]],
                         ["child", "child", "off_host", "same_page", "http", "query", "other_format"])
        self.assertNotIn("private", json.dumps(got))
        with patch("wide_web_search.sitemap_parser.MAX_CHILDREN", 1):
            limited = scan(doc)
        self.assertEqual(limited["children"][0]["rank"], 1)
        self.assertEqual(sum(limited["omitted_children"].values()), 6)
        self.assertEqual(limited["omitted_children"]["child"], 1)

    def test_only_map_requests_accept_a_gzip_file(self):
        url = PAGE + ".gz"
        self.assertEqual(allowed_map(url, {"example.org"}), url)
        self.assertEqual(allowed_path(url, {"example.org"}), "")
        for bad in [url + "#a", url + "?q=b", url.replace("https", "http"),
                    "https://other.example.org/file.gz", "https://example.org:8443/file.gz"]:
            self.assertEqual(allowed_map(bad, {"example.org"}), "")

    def test_skip_ambiguous_locations_and_protect_withheld_urls(self):
        got = scan("""<urlset>
          <url><loc>https://example.org/moon?</loc><loc>https://example.org/another</loc></url>
          <url><loc>https://example.org/moon?token=private-value</loc></url>
          <url><loc>https://elsewhere.org/moon</loc></url>
          <url><loc>https://example.org/moon.pdf</loc></url>
          <url><loc>https://example.org:8080/moon</loc></url>
          <url><loc>moon</loc></url><url/><url><loc><url>https://example.org/moon</url></loc></url>
          <bogus/>
        </urlset>""")
        self.assertEqual(got["entries"], 8)
        self.assertEqual(got["examined"], 4)
        self.assertEqual(got["warnings"], {"unexpected_element": 1})
        self.assertEqual(got["skipped"], {"ambiguous_loc": 1, "missing_loc": 2, "invalid_loc": 1})
        self.assertEqual([r["status"] for r in got["items"]], ["query", "off_host", "other_format", "other_format"])
        self.assertEqual(got["candidate_urls"], 0)
        self.assertNotIn("private-value", json.dumps(got))

    def test_rare_match_survives_a_long_prefix_of_broad_matches(self):
        paths = [f"eclipse/{i}" for i in range(600)] + ["lunar-eclipse/special"]
        data = scan(urlset(*paths), "eclipse", "lunar eclipse")
        self.assertEqual((data["matches"], data["remaining"]), (601, 101))
        self.assertEqual(len(data["items"]), 500)
        self.assertEqual(data["items"][-1]["rank"], 601)
        self.assertEqual(data["items"][-1]["matched"], ["eclipse", "lunar eclipse"])
        self.assertEqual(len({r["url"] for r in data["items"]}), 500)
        self.assertEqual(data["matched_positions"], {"eclipse": 601, "lunar eclipse": 1})
        self.assertEqual(data["candidate_positions"], data["matched_positions"])

    def test_unavoidable_omissions_count_both_excluded_links_and_distinct_candidates(self):
        data = scan(urlset("moon", "moon/2", "tides", "tides.pdf", "phases"),
                    "moon", "tides", "phases", limit=2)
        self.assertEqual(data["matched_positions"], {"moon": 2, "tides": 2, "phases": 1})
        self.assertEqual(data["candidate_positions"], {"moon": 2, "tides": 1, "phases": 1})
        self.assertEqual([r["rank"] for r in data["items"]], [1, 3])
        self.assertEqual(data["remaining"], 3)

    def test_unique_urls_get_the_first_slots_but_counts_are_complete(self):
        got = scan(urlset("moon.pdf", "moon", "moon", "moon", "moon/one", "moon/two"), limit=2)
        self.assertEqual(got["matches"], 6)
        self.assertEqual(got["remaining"], 4)
        self.assertEqual(got["candidate_urls"], 3)
        self.assertEqual([i["rank"] for i in got["items"]], [2, 5])
        self.assertEqual(got["omitted_matches"], {"candidate": 3, "other_format": 1})
        for n in (0, 20001, True, 2.0):
            with self.assertRaises(ValueError):
                scan(urlset("moon"), limit=n)

    def test_bad_or_incomplete_input_does_not_publish_a_partial_result(self):
        for data, reason in [
            (b"", "empty_sitemap"), ("<html/>", "unsupported_sitemap"),
            ('<urlset xmlns="urn:unrecognized"/>', "unsupported_sitemap"),
            ("<urlset><url>", "invalid_xml"), (b"\xff", "unsupported_encoding"),
            (b"\x1f\x8bcorrupt", "invalid_gzip"), ("random words", "unsupported_sitemap"),
            ("<!DOCTYPE urlset><urlset/>", "unsupported_xml_declaration"),
            (urlset("moon")[:-3], "invalid_xml"),
            ("<urlset>" + "<a>" * 24 + "</a>" * 24 + "</urlset>", "map_structure_limit"),
        ]:
            with self.subTest(reason=reason), self.assertRaises(FetchError) as exc:
                scan(data)
            self.assertEqual(exc.exception.reason, reason)
        with patch("wide_web_search.sitemap_parser.MAX_BYTES", 100):
            for body, expected in [(b"a" * 101, "response_too_large"),
                                   (gzip.compress(b"a" * 101), "expanded_map_too_large")]:
                with self.assertRaises(FetchError) as exc:
                    scan(body)
                self.assertEqual(exc.exception.reason, expected)
        with patch("wide_web_search.sitemap_parser.MAX_ENTRIES", 2), self.assertRaises(FetchError) as exc:
            scan(urlset("moon", "other", "sun"))
        self.assertEqual(exc.exception.reason, "map_entry_limit")


def index(*urls):
    return (
        f"<sitemapindex {NS}>" + "".join(
            f"<sitemap><loc>{u}</loc></sitemap>" for u in urls
        ) + "</sitemapindex>"
    ).encode()


def policy(*urls):
    return RULES + "".join("Sitemap: " + u + "\n" for u in urls).encode()


class SavedMaps(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = self.root / "base"
        self.out = self.root / "enriched"
        self.file = self.root / "private-archive.xml"
        self.file.write_text(urlset("moon", "other", "moon/2"), encoding="utf-8")
        export(demo(), self.base)
        for name in ("public_dns", "time.sleep"):
            handle = patch("wide_web_search.reader." + name)
            handle.start()
            self.addCleanup(handle.stop)
        handle = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("offline"))
        handle.start()
        self.addCleanup(handle.stop)

    def inspect(self, **options):
        return read_sitemaps(self.base, snapshots=[(PAGE, self.file)], terms=["Moon"], **options)

    def test_saved_files_add_only_unopened_links_and_keep_original_entry_numbers(self):
        baseline = load(self.base)
        doc = self.inspect()
        export(doc, self.out)
        self.assertTrue(verify(self.out)["ok"])
        again = load(self.out)
        self.assertEqual(again.audit["sitemap_coverage"], doc.audit["sitemap_coverage"])
        self.assertEqual(doc.audit["term_coverage"], baseline.audit["term_coverage"])
        self.assertEqual(len(doc.hits), len(baseline.hits) + 2)
        self.assertEqual(item_page(doc, "m1#3")["items"][0]["url"], "https://example.org/moon/2")
        self.assertEqual(item_page(doc, status="pending")["total"], 2)
        selected = page(again, sitemap="M1#3")
        self.assertEqual(selected["total"], 1)
        hit = selected["results"][0]["matching_hit"]
        self.assertEqual(hit["sitemap"]["read_status"], "pending")
        self.assertEqual(hit["sitemap"]["entry"], 3)
        self.assertEqual(hit["kind"], "outbound_link")
        self.assertEqual(hit["snippet"], "")
        self.assertEqual(hit["quote"], "")
        self.assertNotIn("private-archive", json.dumps(doc.audit))
        self.assertEqual(mentions(doc, "Moon")["total"], mentions(baseline, "Moon")["total"])
        for address in ("M0", "M1#2", "M1#03", "M10", "M1#300000000000000000000"):
            with self.assertRaises(ValueError):
                item_page(doc, address)

    def test_omitted_and_unindexed_urls_stay_visible(self):
        doc = self.inspect(max_matches=1)
        report = doc.audit["sitemap_coverage"]
        self.assertEqual((report["matches"], report["remaining"], report["urls"]), (2, 1, 1))
        self.assertEqual(doc.audit["sitemaps"][0]["unindexed_urls"], 1)
        self.assertIn("sitemap_limit", {row["code"] for row in doc.audit["gaps"]})
        with patch("wide_web_search.sitemaps.MAX_LINES", 1):
            limited = self.inspect()
        self.assertEqual(item_page(limited, status="over_limit")["total"], 1)

    def test_a_local_index_can_never_schedule_a_network_request(self):
        self.file.write_bytes(index("https://example.org/child.xml"))
        doc = self.inspect()
        self.assertEqual(item_page(doc, "M1#1")["items"][0]["map_status"], "offline")
        self.assertEqual(doc.audit["sitemap_coverage"]["pending_maps"], 0)
        export(doc, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("no request")), self.assertRaises(ValueError):
            read_sitemaps(self.out, hosts=["example.org"], resume=True)
        with self.assertRaises(ValueError):
            read_pages(self.out, ["example.org"], sitemap="M1#1")

    def test_declared_indexes_are_fair_deduplicated_and_resumable(self):
        a = "https://example.org/a.xml"
        b = "https://example.org/b.xml.gz"
        c = "https://example.org/c.xml"
        other = "https://another.org/list.xml"
        rows = {
            "https://example.org/robots.txt": policy(PAGE, PAGE, "https://outside.org/map.xml"),
            "https://another.org/robots.txt": policy(other),
            PAGE: index(a, b, c, a, PAGE, "https://outside.org/data.xml"),
            a: index(PAGE, c),
            b: gzip.compress(urlset("moon", "other").encode()),
            c: urlset("moon/more").encode(), other: b"https://another.org/moon",
        }
        observed = []

        def read(request, *_args, **_options):
            observed.append(request.url)
            return rows[request.url]

        with patch("wide_web_search.reader.fetch", side_effect=read):
            first = read_sitemaps(self.base, hosts=["example.org", "another.org"],
                                  terms=["Moon"], max_files=2)
            self.assertEqual(observed, ["https://example.org/robots.txt", "https://another.org/robots.txt", PAGE, other])
            self.assertEqual(first.audit["sitemap_coverage"]["pending_maps"], 3)
            self.assertEqual(first.audit["sitemap_coverage"]["withheld"], 1)
            self.assertEqual(item_page(first, status="map_pending")["total"], 4)
            self.assertEqual(first.audit["sitemap_checks"][0]["duplicates"], 1)
            export(first, self.out)
            observed.clear()
            second = read_sitemaps(self.out, hosts=["example.org"], resume=True, max_files=3)
            self.assertEqual(observed, ["https://example.org/robots.txt", a, b, c])
            info = second.audit["sitemap_coverage"]
            self.assertEqual((info["files"], info["pending_maps"], info["urls"]), (5, 0, 3))
            self.assertEqual(item_page(second, "M1#2")["items"][0]["map_ref"], "M4")
            self.assertEqual(item_page(second, "M3#1")["items"][0]["map_ref"], "M1")
            self.assertEqual(item_page(second, "M4#1")["items"][0]["read_status"], "pending")
            final = self.root / "final"
            export(second, final)
            with self.assertRaises(ValueError):
                read_sitemaps(final, hosts=["example.org"], resume=True)
            self.assertEqual(observed, ["https://example.org/robots.txt", a, b, c])

    def test_single_file_budget_rotates_even_when_first_host_has_more_roots(self):
        b = "https://another.org/map.xml"
        c = "https://example.org/second.xml"
        d = "https://another.org/second.xml"
        with patch("wide_web_search.reader.fetch", side_effect=[
            policy(PAGE, c), policy(b, d), urlset("moon").encode(),
            RULES, b"https://another.org/moon", RULES, urlset("moon/3").encode(),
        ]) as fetch:
            opts = {"hosts": ["example.org", "another.org"], "max_files": 1}
            first = read_sitemaps(self.base, **opts, terms=["Moon"])
            export(first, self.out)
            self.assertEqual(item_page(first, queue=True, limit=1)["next_offset"], 1)
            self.assertEqual(item_page(first, queue=True, offset=1, limit=1)["items"][0]["url"], b)
            second = read_sitemaps(self.out, **opts, resume=True)
            self.assertEqual(second.audit["sitemaps"][-1]["url"], b)
            target = self.root / "target"
            export(second, target)
            third = read_sitemaps(target, **opts, resume=True)
            self.assertEqual(third.audit["sitemaps"][-1]["url"], c)
            self.assertEqual(fetch.call_count, 7)
            self.assertEqual(item_page(third, queue=True)["items"][0]["url"], d)
            with self.assertRaises(ValueError):
                item_page(third, queue=True, sitemap="M1")

    def test_a_stopped_publisher_remains_deferred_across_commands(self):
        a, b = "https://example.org/a.xml", "https://example.org/b.xml"
        other = "https://another.org/other.xml"
        with patch("wide_web_search.reader.fetch", side_effect=[
            policy(PAGE), policy(other), index(a, b), b"https://another.org/moon",
            FetchError("rate_limited", stop=True, delay=120),
        ]) as fetch:
            doc = read_sitemaps(self.base, hosts=["example.org", "another.org"], terms=["Moon"])
        self.assertEqual(fetch.call_count, 5)
        self.assertEqual(doc.audit["sitemaps"][-1]["retry_after_seconds"], 120)
        self.assertEqual(doc.audit["sitemap_coverage"]["deferred_maps"], 1)
        self.assertEqual(item_page(doc, "M1#1")["items"][0]["map_status"], "map_error")
        self.assertEqual(item_page(doc, status="map_deferred")["total"], 1)
        self.assertEqual(item_page(doc, queue=True)["items"][0]["map_status"], "map_deferred")
        export(doc, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("no recheck")):
            with self.assertRaisesRegex(ValueError, "stopped"):
                read_sitemaps(self.out, hosts=["example.org"], resume=True)
            again = read_sitemaps(self.out, hosts=["example.org"])
            self.assertEqual(again.audit["sitemap_checks"][-1]["reason"], "host_stopped")
            with self.assertRaisesRegex(ValueError, "active hosts"):
                read_pages(self.out, ["example.org"])

    def test_absent_blocked_disallowed_and_empty_are_distinct(self):
        with patch("wide_web_search.reader.fetch", side_effect=[
            RULES, FetchError("http_403", stop=True), b"User-agent: *\nDisallow: /sitemap.xml\n",
            RULES, b"<urlset/>",
        ]) as fetch:
            none = read_sitemaps(self.base, hosts=["example.org"])
            self.assertEqual(none.audit["sitemap_coverage"]["no_declarations"], 1)
            self.assertEqual(none.audit["sitemap_coverage"]["errors"], 0)
            denied = read_sitemaps(self.base, hosts=["example.org"])
            self.assertEqual(denied.audit["sitemap_coverage"]["errors"], 1)
            self.assertEqual(denied.audit["sitemap_checks"][0]["reason"], "host_stopped/http_403")
            forbidden = read_sitemaps(self.base, urls=[PAGE])
            self.assertEqual(forbidden.audit["sitemaps"][0]["reason"], "robots_denied")
            empty = read_sitemaps(self.base, urls=[PAGE])
            self.assertEqual(empty.audit["sitemap_coverage"]["empty"], 1)
            self.assertIn("sitemap_empty", {r["code"] for r in empty.audit["gaps"]})
            self.assertEqual(fetch.call_count, 5)

    def test_pending_maps_are_specific_to_the_terms_of_each_index(self):
        child = "https://example.org/child.xml"
        with patch("wide_web_search.reader.fetch", side_effect=[
            RULES, index(child), RULES, index(child), RULES,
            urlset("moon").encode(), urlset("stars").encode(),
        ]):
            first = read_sitemaps(self.base, urls=[PAGE], max_files=1, terms=["Moon"])
            export(first, self.out)
            second = read_sitemaps(self.out, urls=[PAGE], max_files=1, terms=["Stars"])
            self.assertEqual(item_page(second, queue=True)["total"], 2)
            folder = self.root / "second"
            export(second, folder)
            final = read_sitemaps(folder, hosts=["example.org"], resume=True)
            self.assertEqual(item_page(final, "M1#1")["items"][0]["map_ref"], "M3")
            self.assertEqual(item_page(final, "M2#1")["items"][0]["map_ref"], "M4")
            self.assertEqual(final.audit["sitemap_coverage"]["pending_maps"], 0)
            self.assertEqual(final.audit["sitemap_coverage"]["urls"], 2)

    def test_validate_all_inputs_before_any_connection(self):
        host = ["example.org"]
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("no connection")):
            for extra in (
                {"urls": ["http://example.org/map"]}, {"terms": [""]}, {"timeout": 40},
                {"urls": [PAGE + "?key=private"]}, {"urls": [PAGE, PAGE]},
                {"hosts": host * 2}, {"snapshots": [(PAGE, self.base)]},
                {"max_files": 13}, {"max_matches": 20_000}, {"max_matches": 0},
                {"max_files": 1, "urls": [PAGE], "snapshots": [(PAGE, self.file)]},
                {"resume": True, "urls": [PAGE]}, {"resume": True, "terms": ["Moon"]},
                {"hosts": []}, {"hosts": ["localhost"]},
            ):
                with self.subTest(extra=extra), self.assertRaises(ValueError):
                    read_sitemaps(self.base, **{"hosts": host, **extra})

    def test_read_exact_position_and_separate_observations(self):
        export(self.inspect(), self.out)
        with patch("wide_web_search.reader.fetch", side_effect=[
            RULES, b"<p>Moon station measured a lunar eclipse.</p>",
        ]) as fetch:
            doc = read_pages(self.out, ["example.org"], sitemap="M1#3")
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.args[0].url, "https://example.org/moon/2")
        self.assertEqual(doc.audit["sitemap_coverage"]["with_excerpts"], 1)
        self.assertEqual(item_page(doc, "M1#1")["items"][0]["read_status"], "pending")
        outcome = item_page(doc, "M1#3", status="quoted")["items"][0]
        self.assertEqual(outcome["term_checks"], {"quoted": ["Moon"]})
        self.assertEqual(doc.hits[outcome["first_excerpt"] - 1]["kind"], "page_excerpt")
        self.assertEqual(mentions(doc, "lunar eclipse", scope="quote")["total"], 1)
        self.assertEqual(page(doc, sitemap="M1#3")["results"][0]["matching_hit"]["quote"], "")
        self.assertEqual(doc.audit["publisher_coverage"]["sitemap_only"], 2)
        self.assertEqual(doc.audit["publisher_coverage"]["additional_with_excerpt"], 1)
        self.assertEqual(doc.audit["publisher_coverage"]["additional_link_only"], 1)
        with self.assertRaisesRegex(ValueError, "single publisher"):
            read_pages(self.out, ["example.org"], sitemap="M1#3", headline="H1")

    def test_combined_reports_resolve_the_right_batch_and_entry(self):
        export(self.inspect(), self.out)
        other = self.root / "other"
        export(update_demo(), other)
        latest = read_sitemaps(other, snapshots=[(PAGE, self.file)], terms=["Moon"])
        export(latest, self.root / "second")
        joined = combine([self.out, self.root / "second"])
        self.assertEqual([r["ref"] for r in joined.audit["sitemaps"]], ["R1/M1", "R2/M1"])
        self.assertEqual(page(joined, batch="R1", sitemap="R2/M1#3")["total"], 0)
        self.assertEqual(page(joined, batch="R2", sitemap="R2/M1#3", change="repeat")["total"], 1)
        with self.assertRaisesRegex(ValueError, "unknown sitemap"):
            item_page(joined, "M1#3")
        export(joined, self.root / "joined")
        self.file.write_text(urlset("other", "moon/2"), encoding="utf-8")
        appended = read_sitemaps(self.root / "joined", snapshots=[(PAGE, self.file)], terms=["Moon"])
        self.assertEqual(appended.audit["sitemaps"][-1]["ref"], "R3/M3")
        self.assertEqual(appended.hits[-1]["contribution"], "repeat")
        self.assertEqual(item_page(appended, "R3/M3#2")["items"][0]["url"], "https://example.org/moon/2")

    def test_publisher_union_keeps_three_channels_and_known_urls_distinct(self):
        doc = sitemap_demo()
        report = doc.audit["publisher_coverage"]
        for name, total in (
            ("additional", 7), ("sitemap_only", 3), ("all_three", 1), ("known", 1),
            ("feed_sitemap", 1), ("headline_sitemap", 1), ("both", 0), ("feed_only", 1),
        ):
            self.assertEqual(page(doc, publisher_group=name)["total"], total)
        self.assertEqual(report["additional_urls"], report["combined_urls"] - report["baseline_urls"])
        self.assertEqual(page(doc, publisher_group="known", sitemap="M1#3")["total"], 1)
        self.assertEqual(page(doc, publisher_group="all_three", sitemap="M1#4")["total"], 1)
        self.assertEqual(page(doc, sitemap="M1#1")["results"][0]["url"], "https://example.org/calibration")
        self.assertEqual(page(doc, sitemap="M1#10")["results"][0]["url"], "https://example.org/archive")
        self.assertEqual(mentions(doc, "标定补遗")["total"], 0)
        self.assertEqual(mentions(doc, "历史图册")["total"], 0)
        self.assertEqual(doc.audit["sitemap_coverage"]["additional_urls"], 3)
        self.assertNotIn("children", summary(doc)["sitemaps"][1])
        self.assertNotIn("items", summary(doc)["sitemaps"][0])

    def test_cli_snapshot_page_and_read(self):
        args = ("sitemaps", self.base, "--snapshot", PAGE, self.file, "--term", "Moon", "--out", self.out)
        code, result = command(*args)
        self.assertEqual((code, result["sitemap_coverage"]["urls"]), (0, 2))
        first = command("sitemap-items", self.out, "--status", "pending", "--top", 1)[1]
        self.assertEqual((first["next_offset"], first["items"][0]["rank"]), (1, 1))
        last = command("sitemap-items", self.out, "--offset", 1, "--top", 1)[1]
        self.assertEqual(last["items"][0]["rank"], 3)
        self.assertIsNone(last["next_offset"])
        self.assertEqual(command("sitemap-items", self.out, "--queue")[1]["total"], 0)
        self.assertEqual(command("sitemap-items", self.out, "--top", 101)[0], 2)
        self.assertEqual(command("sitemap-items", self.out, "--offset", -1)[0], 2)
        self.assertEqual(command("inspect", self.out, "--sitemap", "M1#2")[0], 2)
        selected = command("inspect", self.out, "--sitemap", "M1#3")[1]["results"][0]
        hit = command("inspect", self.out, "--id", selected["id"], "--sitemap", "M1#3")[1]["observations"]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["sitemap"]["entry"], 3)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, b"<p>Moon.</p>"]):
            code, report = command("read", self.out, "--sitemap", "M1#3", "--host", "example.org",
                                   "--out", self.root / "read")
        self.assertEqual((code, report["sitemap_coverage"]["with_excerpts"]), (0, 1))
        self.assertTrue(command("verify", self.root / "read")[1]["ok"])
        self.assertEqual(command(*args)[0], 2)

    def test_cli_resume_uses_a_new_folder_and_never_contacts_a_host_for_invalid_output(self):
        args = ("sitemaps", self.base, "--host", "example.org", "--max-files", 1, "--term", "Moon")
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("network")):
            self.assertEqual(command(*args, "--out", self.base)[0], 2)
        child = "https://example.org/latest.xml"
        with patch("wide_web_search.reader.fetch", side_effect=[
            policy(PAGE), index(child), RULES, urlset("moon").encode(),
        ]):
            code, doc = command(*args, "--out", self.out)
            self.assertEqual((code, doc["sitemap_coverage"]["pending_maps"]), (0, 1))
            self.assertNotIn("roots", doc["sitemap_checks"][0])
            self.assertEqual(doc["sitemap_checks"][0]["retained"], 1)
            self.assertEqual(command("sitemap-items", self.out, "--queue")[1]["items"][0]["url"], child)
            target = self.root / "resumed"
            code, final = command("sitemaps", self.out, "--resume", "--host", "example.org", "--out", target)
            self.assertEqual((code, final["sitemap_coverage"]["pending_maps"]), (0, 0))
            self.assertEqual(final["sitemap_coverage"]["urls"], 1)
            self.assertEqual(command("sitemap-items", self.out, "--queue")[1]["total"], 1)
            for folder in (self.base, self.out, target):
                self.assertTrue(command("verify", folder)[1]["ok"])

    def test_filter_by_the_exact_recorded_term_even_when_it_is_in_an_alternative_label(self):
        self.file.write_text(urlset("eclipse", "solar-eclipse", "lunar-eclipse", "eclipse#watch"), encoding="utf-8")
        code, info = command("sitemaps", self.base, "--snapshot", PAGE, self.file,
                             "--term", "eclipse", "--term", "Lunar Eclipse", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertEqual(info["sitemaps"][0]["term_counts"][1], {
            "term": "Lunar Eclipse", "matches": 1, "retained": 1,
            "eligible": 1, "indexed": 1, "unindexed": 0, "quoted": 0,
        })
        code, selected = command("sitemap-items", self.out, "--matched-term", "LUNAR ECLIPSE")
        self.assertEqual((code, selected["total"]), (0, 1))
        self.assertEqual(selected["items"][0]["rank"], 3)
        self.assertEqual(command("sitemap-items", self.out, "--matched-term", "lunar")[0], 2)
        with patch("wide_web_search.reader.fetch", side_effect=[
            RULES, b"<p>The lunar eclipse will be visible.</p>",
        ]) as fetch:
            code, report = command("read", self.out, "--sitemap", "M1", "--host", "example.org",
                                   "--matched-term", "lunar eclipse", "--out", self.root / "read")
        self.assertEqual((code, fetch.call_count), (0, 2))
        self.assertEqual(fetch.call_args.args[0].url, "https://example.org/lunar-eclipse")
        self.assertEqual(report["read_scope"]["matched_term"], "Lunar Eclipse")
        self.assertEqual(report["reads"][0]["terms"], ["Lunar Eclipse"])
        self.assertEqual(report["sitemaps"][0]["term_counts"][1]["quoted"], 1)
        with self.assertRaisesRegex(ValueError, "choose a publisher"):
            read_pages(self.out, ["example.org"], matched_term="eclipse")

    def test_report_shows_which_words_lose_positions_under_a_small_budget(self):
        self.file.write_text(urlset("eclipse", "eclipse/a", "moon", "tides", "tides.pdf"), encoding="utf-8")
        doc = read_sitemaps(self.base, snapshots=[(PAGE, self.file)], max_matches=2,
                            terms=["eclipse", "moon", "tides", "none"])
        stats = doc.audit["sitemaps"][0]["term_counts"]
        self.assertEqual([r["matches"] for r in stats], [2, 1, 2, 0])
        self.assertEqual([r["retained"] for r in stats], [1, 1, 0, 0])
        self.assertEqual([r["eligible"] for r in stats], [2, 1, 1, 0])
        self.assertEqual([r["unindexed"] for r in stats], [1, 0, 1, 0])
        self.assertEqual(item_page(doc, matched_term="tides")["total"], 0)
        legacy = doc.audit["sitemaps"][0]
        for field in ("matched_positions", "candidate_positions"):
            legacy.pop(field)
        export(doc, self.out)
        # Legacy reports did not record the distribution of omitted matches.
        self.assertEqual(load(self.out).audit["sitemaps"][0]["term_counts"], [])

    def test_position_counters_must_agree_with_the_saved_rows(self):
        doc = self.inspect()
        doc.audit["sitemaps"][0]["matched_positions"]["Moon"] = 1
        export(doc, self.out)
        with self.assertRaisesRegex(ValueError, "position counts"):
            load(self.out)
