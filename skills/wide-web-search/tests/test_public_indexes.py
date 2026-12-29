"""Public web and literature adapters, literal search and long feed markup."""

import json
import unittest
from urllib.parse import parse_qs, urlsplit

from wide_web_search.catalog import settings
from wide_web_search.endpoints import request_for
from wide_web_search.model import Question, Task
from wide_web_search.parsers import parse
from wide_web_search.transport import FetchError


def task(source, text="solar wind", angle="base"):
    return Task(source, Question(text, "en", angle), 1, 2)


def params(*args):
    return parse_qs(urlsplit(request_for(task(*args), ("en",)).url).query)


class PublicIndexes(unittest.TestCase):
    def test_defaults_and_explicit_choices(self):
        for mode in ("deep", "exhaustive"):
            self.assertTrue({"mwmbl", "europepmc"} <= set(settings("Orion", mode=mode).sources))
        self.assertEqual(settings("Orion", workers=2, sources=["hn"]).sources, ("hn",))
        self.assertEqual(settings("Orion", workers=2).workers, 2)
        self.assertEqual(settings("Orion").workers, 8)

    def test_mwmbl_spans_and_natural_page(self):
        self.assertEqual(params("mwmbl", "ice & snow"), {"s": ["ice & snow"]})
        row = {"url": "https://example.net/wind", "title": [{"value": "太"}, {"value": "阳风"}],
               "extract": [{"value": "Solar"}, {"value": " "}, {"value": "wind"}]}
        batch = parse(task("mwmbl"), json.dumps([
            None, {**row, "url": "file:///tmp/x"}, {**row, "title": [3]}, row, row, row,
        ]).encode())
        self.assertEqual(batch.dropped, 3)
        self.assertEqual(batch.extra, 1)
        self.assertEqual(batch.items[0].title, "太阳风")
        self.assertEqual(batch.items[0].snippet, "Solar wind")
        self.assertFalse(parse(task("mwmbl"), b"[]").items)
        with self.assertRaises(FetchError):
            parse(task("mwmbl"), b'{"error": "limit"}')

    def test_literature_identifier_and_date(self):
        q = params("europepmc", 'solar" OR TITLE:"wind')
        self.assertEqual(q["query"], ['TITLE:"solar OR TITLE: wind"'])
        self.assertEqual(q["pageSize"], ["2"])
        row = {"source": "MED", "id": "123", "title": "Solar wind", "pubYear": "2013",
               "firstPublicationDate": "2012-11-30", "journalTitle": "Test"}
        batch = parse(task("europepmc"), json.dumps({
            "hitCount": 6, "resultList": {"result": [
                {**row, "id": "/../x"}, {**row, "source": "BAD!"}, row,
            ]},
        }).encode())
        self.assertEqual(batch.dropped, 2)
        self.assertTrue(batch.more)
        self.assertEqual(batch.items[0].url, "https://europepmc.org/article/MED/123")
        self.assertEqual(batch.items[0].published, "2012-11-30")
        self.assertEqual(batch.items[0].date_kind, "first_published")
        self.assertEqual(batch.items[0].publisher, "Test")

    def test_phrase_scope(self):
        self.assertEqual(params("google-news")["q"], ['"solar wind"'])
        self.assertEqual(params("archive")["q"], ['(title:"solar wind" OR subject:"solar wind")'])
        for source in ("archive", "google-news"):
            for text in ("solar OR wind", "title:solar", '"solar wind"', "site:example.com wind"):
                self.assertEqual(params(source, text)["q"], [text])
            self.assertEqual(params(source, "solar wind", "lead")["q"], ["solar wind"])

    def test_long_tracking_links_do_not_become_news_snippets(self):
        data = '<rss><channel><item><title>Sun</title><link>https://example.net/</link>'
        data += '<description><![CDATA[<a href="https://example.net/' + 'x' * 800
        data += '">Solar wind</a>]]></description></item></channel></rss>'
        self.assertEqual(parse(task("google-news"), data.encode()).items[0].snippet, "Solar wind")
