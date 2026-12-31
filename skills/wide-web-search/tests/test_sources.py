"""One fixture per provider plus malformed pages and service failure cases."""

import gzip
import io
import json
import os
import ssl
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from wide_web_search.catalog import PUBLIC, SOURCES, configured, source_list
from wide_web_search.endpoints import request_for
from wide_web_search.model import Question, RequestSpec, Task
from wide_web_search.parsers import parse
from wide_web_search.transport import FetchError, NoRedirect, fetch, read_bounded, retry_seconds

URL = "https://example.org/result"
EN = Question("Moon", "en", "base")
JSON = {
    "wiby": [{"Title": "Moon", "URL": URL, "Snippet": "A satellite"}],
    "wiki-citations": {"query": {"pages": [{"ns": 0, "title": "Moon", "revisions": [
        {"slots": {"main": {"content": "{{cite web|title=Moon landing|url=" + URL + "}}"}}}
    ]}]}},
    "wiki-links": {"query": {"pages": [{"title": "Moon", "extlinks": [{"url": URL}]}]}},
    "wikipedia": {
        "query": {
            "pages": [
                {
                    "index": 1,
                    "title": "Moon",
                    "langlinks": [{"lang": "zh", "title": "月球"}],
                    "extract": "Satellite",
                }
            ]
        }
    },
    "wikidata": {
        "search": [
            {
                "label": "月球",
                "match": {"text": "Moon"},
                "display": {"label": {"language": "zh"}},
                "id": "Q405",
            }
        ]
    },
    "wikinews": {
        "query": {"search": [{"title": "Moon launch", "snippet": "<span>Moon</span> report"}]}
    },
    "wiktionary": {"query": {"search": [{"title": "月球", "snippet": "Moon"}]}},
    "wikiquote": {"query": {"search": [{"title": "月球", "snippet": "月球语录"}]}},
    "wikibooks": {"query": {"search": [{"title": "天文/月球", "snippet": "天文课本"}]}},
    "wikisource": {"query": {"search": [{"title": "静夜思", "snippet": "举头望明月"}]}},
    "kocpc": [
        {
            "link": "https://www.kocpc.com.tw/archives/1234",
            "title": {"rendered": "蘋果的新產品"},
            "date": "2024-09-10T12:00:00",
        }
    ],
    "crossref": {
        "message": {
            "total-results": 3,
            "items": [{"title": ["Moon"], "URL": URL, "published": {"date-parts": [[2019, 2, 1]]}}],
        }
    },
    "datacite": {
        "data": [
            {
                "id": "10.12/data",
                "attributes": {"titles": [{"title": "Moon"}], "publicationYear": 2023},
            }
        ],
        "meta": {"total": 1},
    },
    "openalex": {"results": [{"title": "Moon", "doi": URL}], "meta": {"count": 1}},
    "mwmbl": [{"url": URL, "title": [{"value": "Moon"}], "extract": []}],
    "europepmc": {"hitCount": 1, "resultList": {"result": [
        {"id": "123", "source": "MED", "title": "Moon"},
    ]}},
    "archive": {"response": {"docs": [{"identifier": "moon_1", "title": "Moon"}], "numFound": 1}},
    "openlibrary": {
        "docs": [{"key": "/works/OL1W", "title": "Moon", "author_name": ["Alice"]}],
        "numFound": 1,
    },
    "github": {
        "items": [{"html_url": URL, "full_name": "example/moon", "private": False}],
        "total_count": 1,
    },
    "hn": {
        "hits": [{"title": "Moon", "objectID": "11", "created_at": "2026-01-04T13:00:20Z"}],
        "nbPages": 3,
    },
    "stackoverflow": {
        "items": [{"title": "Moon &amp; Earth", "link": URL, "creation_date": 1609459200}],
        "has_more": True,
    },
    "gdelt": {"articles": [{"url": URL, "title": "Moon", "seendate": "20210203T100000Z"}]},
    "brave": {
        "web": {"results": [{"title": "Moon", "url": URL, "description": "<strong>moon</strong>"}]},
        "query": {"more_results_available": True},
    },
    "brave-news": {"results": [{"title": "Moon", "url": URL}]},
    "bocha": {
        "code": 200,
        "data": {
            "webPages": {
                "value": [
                    {"name": "月球", "url": URL, "summary": "月球是卫星", "siteName": "示例"}
                ],
                "totalEstimatedMatches": 11,
            }
        },
    },
    "tavily": {"results": [{"title": "Moon", "url": URL, "content": "Satellite"}]},
    "searxng": {
        "results": [{"title": "Moon", "url": URL, "content": "Satellite"}],
        "unresponsive_engines": [["demo", "error"]],
    },
}
RAW = {
    "duckduckgo": b'<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fresult">A <b>Moon</b></a><a class="result__snippet">Our &amp; theirs</a>',
    "bing-news": b'<rss xmlns:n="https://www.bing.com/news"><channel><item><title>Moon</title><link>https://www.bing.com/news/apiclick.aspx?ref=FexRss&amp;url=https%3A%2F%2Fexample.org%2Fresult</link><n:Source>Newsroom</n:Source></item></channel></rss>',
    "google-news": b"<rss><channel><item><title>Moon</title><link>https://example.org/result</link><source>Example</source><pubDate>Tue, 08 Oct 2024 12:00:00 GMT</pubDate></item></channel></rss>",
    "arxiv": b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Moon</title><id>http://arxiv.org/abs/1100.001</id><summary>Example</summary><author><name>Lee</name></author></entry></feed>',
}
EXAMPLES = {**{key: json.dumps(data).encode() for key, data in JSON.items()}, **RAW}
CONFIG = {
    "BRAVE_SEARCH_API_KEY": "fixture-value",
    "BOCHA_API_KEY": "fixture-value",
    "TAVILY_API_KEY": "fixture-value",
    "WWS_SEARXNG_URL": "https://meta.example.org/api",
}


def task(name, page=1):
    return Task(name, EN, page, 10)


class Sources(unittest.TestCase):
    def test_all_public_providers_can_build_requests_without_keys(self):
        with patch.dict(os.environ, {}, clear=True):
            for name in PUBLIC:
                with self.subTest(name=name):
                    self.assertTrue(configured(name))
                    self.assertTrue(
                        request_for(task(name), ("en", "zh")).url.startswith("https://")
                    )

    def test_every_provider_has_a_record(self):
        self.assertEqual(set(SOURCES), set(EXAMPLES))
        for source, data in EXAMPLES.items():
            with self.subTest(source=source):
                row = parse(task(source), data)
                self.assertEqual(len(row.items), 1)
                self.assertTrue(row.items[0].url.startswith("https://"))
                self.assertTrue(row.items[0].title)

    def test_optional_endpoints_do_not_leak_keys(self):
        with patch.dict(os.environ, CONFIG):
            for name in set(SOURCES) - set(PUBLIC):
                req = request_for(task(name), ("en",))
                self.assertNotIn("fixture-value", req.url)
                self.assertNotIn("fixture-value", repr(req))
                self.assertNotIn("fixture-value", json.dumps(source_list()))
                if name != "searxng":
                    self.assertIn("fixture-value", str(req.headers))
            self.assertTrue(
                request_for(task("searxng"), ("en",)).url.startswith(
                    "https://meta.example.org/api/search?"
                )
            )
            self.assertEqual(json.loads(request_for(task("bocha", 2), ("en",)).body)["page"], 2)

    def test_missing_and_invalid_settings_are_disabled(self):
        with patch.dict(
            os.environ,
            {"WWS_SEARXNG_URL": "http://localhost:8080", "TAVILY_API_KEY": "bad\nheader"},
            clear=True,
        ):
            for source in set(SOURCES) - set(PUBLIC):
                self.assertFalse(configured(source))
                with self.assertRaisesRegex(FetchError, "not_configured"):
                    request_for(task(source), ("zh",))

    def test_endpoint_encoding_and_offsets(self):
        for name, key, expected in (
            ("hn", "page", "1"),
            ("arxiv", "start", "10"),
            ("wikipedia", "gsroffset", "10"),
            ("crossref", "offset", "10"),
        ):
            params = parse_qs(urlsplit(request_for(task(name, 2), ("en", "zh")).url).query)
            self.assertEqual(params[key], [expected])
        q = "测试 & another=2 # ?"
        req = request_for(Task("duckduckgo", Question(q, "zh", "base"), 1, 8), ("zh",))
        self.assertEqual(parse_qs(urlsplit(req.url).query), {"q": [q]})

    def test_web_snippet_and_redirect(self):
        item = parse(task("duckduckgo"), RAW["duckduckgo"]).items[0]
        self.assertEqual(item.title, "A Moon")
        self.assertEqual(item.url, URL)
        self.assertEqual(item.snippet, "Our & theirs")

    def test_empty_is_distinct_from_blocked(self):
        self.assertFalse(
            parse(task("duckduckgo"), b'<div class="no-results">No results</div>').items
        )
        self.assertFalse(parse(task("wikipedia"), b'{"batchcomplete":true}').items)
        for data in (
            b'<form id="challenge-form">',
            b'<form id="anomaly-form">',
            b"<p>Unexpected response</p>",
        ):
            with self.assertRaises(FetchError) as ctx:
                parse(task("duckduckgo"), data)
            self.assertTrue(ctx.exception.stop)

    def test_expansion_requires_unambiguous_matches(self):
        self.assertEqual(
            parse(task("wikipedia"), EXAMPLES["wikipedia"]).suggestions[0].text, "月球"
        )
        self.assertEqual(parse(task("wikidata"), EXAMPLES["wikidata"]).suggestions[0].text, "月球")
        original = JSON["wikidata"]["search"][0]
        variants = [dict(original, label="旁支"), dict(original, label="site:malformed")]
        multiple = {"search": [original, variants[0]]}
        self.assertFalse(parse(task("wikidata"), json.dumps(multiple).encode()).suggestions)
        self.assertFalse(
            parse(task("wikidata"), json.dumps({"search": [variants[1]]}).encode()).suggestions
        )
        alt = Task("wikipedia", Question("Moon orbit", "en", "base"), 1, 10)
        self.assertFalse(parse(alt, EXAMPLES["wikipedia"]).suggestions)

    def test_dates_are_labeled(self):
        for name, value, kind in (
            ("google-news", "2024-10-08", "published"),
            ("crossref", "2019-02-01", "published"),
            ("hn", "2026-01-04", "submitted"),
            ("stackoverflow", "2021-01-01", "asked"),
            ("gdelt", "2021-02-03", "indexed"),
        ):
            item = parse(task(name), EXAMPLES[name]).items[0]
            self.assertEqual((item.published, item.date_kind), (value, kind))

    def test_link_leads_have_provenance(self):
        item = parse(task("wiki-links"), EXAMPLES["wiki-links"]).items[0]
        self.assertEqual(item.via, "https://en.wikipedia.org/wiki/Moon")
        self.assertFalse(item.snippet)

    def test_missing_title_keeps_doi(self):
        data = {"message": {"items": [{"DOI": "10.123/abc", "title": [""]}], "total-results": 1}}
        batch = parse(task("crossref"), json.dumps(data).encode())
        self.assertEqual(batch.items[0].title, "https://doi.org/10.123/abc")
        self.assertIn("missing_title", batch.warnings)
        self.assertEqual(batch.dropped, 0)

    def test_malformed_response_is_not_empty_success(self):
        for name, payload in (
            ("hn", b"{bad"),
            ("arxiv", b"<html/>"),
            ("google-news", b"<rss/><error>"),
            ("wikipedia", b'{"error":"fail"}'),
            ("stackoverflow", b'{"items":[],"has_more":false,"backoff":"NaN"}'),
            ("brave", b'{"invalid":1}'),
            ("bocha", b'{"code":401}'),
        ):
            with self.subTest(name=name), self.assertRaises(FetchError):
                parse(task(name), payload)

    def test_untrusted_xml_and_urls(self):
        with self.assertRaisesRegex(FetchError, "invalid_xml"):
            parse(
                task("google-news"), b'<!DOCTYPE rss [<!ENTITY ex "example">]><rss><channel/></rss>'
            )
        with self.assertRaisesRegex(FetchError, "no_usable"):
            parse(task("tavily"), b'{"results":[{"title":"X","url":"javascript:x"}]}')

    def test_provider_truncation(self):
        data = {"results": [{"title": "a", "url": URL}, {"title": "b", "url": URL + "/b"}]}
        response = parse(Task("tavily", EN, 1, 1), json.dumps(data).encode())
        self.assertTrue(response.more)
        self.assertEqual(len(response.items), 1)
        self.assertIn("page_clipped", response.warnings)

    def test_partial_github_response_and_private_records(self):
        obj = json.loads(EXAMPLES["github"])
        obj["incomplete_results"] = True
        obj["items"].append(dict(obj["items"][0], private=True))
        result = parse(task("github"), json.dumps(obj).encode())
        self.assertEqual((len(result.items), result.dropped), (1, 1))
        self.assertIn("provider_incomplete", result.warnings)


class Network(unittest.TestCase):
    def test_backoff_header(self):
        self.assertEqual(retry_seconds("35"), 35)
        self.assertEqual(retry_seconds("invalid"), 0)
        self.assertLessEqual(retry_seconds("999999"), 86400)
        with patch("wide_web_search.transport.time.time", return_value=0):
            self.assertEqual(retry_seconds("Thu, 01 Jan 1970 00:01:00 GMT"), 60)

    def test_response_size_and_compression(self):
        for size in (32, 200):
            response = io.BytesIO(gzip.compress(b"x" * size))
            response.headers = {"Content-Encoding": "gzip"}
            if size > 100:
                with self.assertRaisesRegex(FetchError, "too_large"):
                    read_bounded(response, 100)
            else:
                self.assertEqual(read_bounded(response, 100), b"x" * size)
        with self.assertRaisesRegex(FetchError, "too_large"):
            read_bounded(io.BytesIO(b"x" * 9), 8)

    def test_no_forwarding_credentials(self):
        self.assertIsNone(
            NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.org")
        )
        with self.assertRaisesRegex(FetchError, "insecure"):
            fetch(RequestSpec("http://example.org"), 2)

    def test_throttle_and_transient(self):
        with patch("wide_web_search.transport.build_opener") as make:
            for status, delay, transient in ((429, 35, False), (503, 2, True), (403, 0, False)):
                make.return_value.open.side_effect = HTTPError(
                    URL, status, "", {"Retry-After": str(delay)}, io.BytesIO()
                )
                with self.assertRaises(FetchError) as ctx:
                    fetch(RequestSpec(URL), 5)
                self.assertEqual(ctx.exception.delay, delay)
                self.assertEqual(ctx.exception.retryable, transient)
                self.assertEqual(ctx.exception.stop, not transient)

    def test_network_failures_are_redacted(self):
        with patch("wide_web_search.transport.build_opener") as make:
            for error, reason in (
                (URLError(ssl.SSLError("secret")), "tls_error"),
                (TimeoutError("secret"), "timeout"),
                (URLError("secret"), "network_error"),
            ):
                make.return_value.open.side_effect = error
                with self.assertRaises(FetchError) as ctx:
                    fetch(RequestSpec(URL), 5)
                self.assertEqual(str(ctx.exception), reason)
