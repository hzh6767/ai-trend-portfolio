import json
import unittest
from unittest.mock import patch

from wide_web_search.syndication import (
    MAX_BYTES,
    MAX_ENTRIES,
    FeedError,
    day,
    html_text,
    parse_feed,
)

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:atom="http://www.w3.org/2005/Atom">
 <channel>
  <title>Station &amp; Observatory</title>
  <atom:link href="/archive" rel="next"/>
  <item>
   <link>https://example.org/news/one</link><title>New wind sensor</title>
   <description><![CDATA[<p>HF-<b>29</b> &amp; its successor.</p>
      <img src="https://example.org/art"><script>Not visible</script>]]></description>
   <content:encoded><![CDATA[<p>Recorded wind speed</p><p>7.2 m/s.</p>]]></content:encoded>
   <pubDate>Tue, 25 Jun 2024 23:30:00 -0500</pubDate>
  </item>
  <item><guid>https://example.org/news/two</guid><title>Backlog</title></item>
  <item><guid isPermaLink="false">https://example.org/no</guid><title>HF-29</title></item>
 </channel>
</rss>"""

ATOM = """<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://example.net/series/">
<title>观测</title>
<entry xml:base="data/">
 <title type="html">新&lt;b&gt;测量&lt;/b&gt;</title>
 <link rel="self" href="index.xml"/>
 <link href="reading.pdf" type="application/pdf"/>
 <link rel="alternate" href="../one"/>
 <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">
   <p>月球<b>背面</b>。</p><p>6 月 25 日。</p>
   <style>omit</style><script>ignore</script>
 </div></content>
 <published>2024-06-25T02:00:00+08:00</published>
 <updated>2025-08-10T00:00:00Z</updated>
</entry>
<entry>
 <id>https://example.net/old</id>
 <summary>依然保留</summary><content src="https://example.net/video"/>
 <updated>2024-07-04T00:00:00Z</updated>
</entry>
</feed>""".encode()


def feed_json(items, **kwargs):
    obj = {"version": "https://jsonfeed.org/version/1.1", "items": items, **kwargs}
    return json.dumps(obj, ensure_ascii=False).encode()


class FeedFormats(unittest.TestCase):
    def test_rss_reads_both_fields_and_respects_guid_semantics(self):
        feed = parse_feed(RSS)
        self.assertEqual(feed.label, "Station & Observatory")
        self.assertEqual(feed.format, "rss")
        self.assertTrue(feed.more)
        self.assertEqual(feed.total, 3)
        first, second, third = feed.entries
        self.assertEqual(first.url, "https://example.org/news/one")
        self.assertEqual(first.fields["description"], "HF-29 & its successor.")
        self.assertEqual(first.fields["content"], "Recorded wind speed 7.2 m/s.")
        self.assertEqual((first.published, first.date_kind), ("2024-06-25", "published"))
        self.assertEqual(second.url, "https://example.org/news/two")
        self.assertEqual(third.url, "")

    def test_atom_keeps_local_calendar_day_and_distinguishes_revision(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("offline")):
            feed = parse_feed(ATOM)
        one, two = feed.entries
        self.assertEqual(one.url, "https://example.net/series/one")
        self.assertEqual(one.title, "新测量")
        self.assertEqual(one.fields["content"], "月球背面。 6 月 25 日。")
        self.assertEqual(one.published, "2024-06-25")
        self.assertEqual(two.url, "https://example.net/old")
        self.assertEqual(two.fields, {"summary": "依然保留"})
        self.assertEqual((two.published, two.date_kind), ("2024-07-04", "updated"))
        self.assertFalse(feed.more)

    def test_rss_1_with_rdf_identity_and_dc_date(self):
        data = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
            xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
            <channel><title>Press office</title></channel>
            <item rdf:about="https://example.org/story">
             <title>Alert</title>
             <dc:date>2024-06-25T17:00:00Z</dc:date>
             <description>Text.</description>
            </item>
            </rdf:RDF>"""
        feed = parse_feed(data)
        self.assertEqual(feed.format, "rdf")
        self.assertEqual(feed.label, "Press office")
        self.assertEqual(feed.entries[0].published, "2024-06-25")
        self.assertEqual(feed.entries[0].url, "https://example.org/story")
        self.assertEqual(feed.entries[0].fields, {"description": "Text."})

    def test_non_absolute_links_need_a_public_base(self):
        data = b"<rss><channel><item><link>../one</link></item></channel></rss>"
        self.assertEqual(parse_feed(data).entries[0].url, "")
        remote = parse_feed(data, "https://example.org/news/list/feed.xml")
        self.assertEqual(remote.entries[0].url, "https://example.org/news/one")

    def test_json_feeds_preserve_text_and_html_as_distinct_fields(self):
        items = [
            {"url": "https://example.org/one", "title": "Ocean",
             "summary": "Preliminary", "content_text": "7 < 8",
             "content_html": "<div>Revised &gt; 6</div>", "date_published": "2020-02-29"},
            {"external_url": "https://example.org/ext", "date_published": "2021-02-29",
             "date_modified": "2024-11-11T00:00:00Z"},
            {"id": "urn:unknown", "title": ["bad"]},
            None,
        ]
        for version in ("1", "1.1"):
            feed = parse_feed(feed_json(
                items, version="https://jsonfeed.org/version/" + version,
                next_url="https://example.org/next",
            ))
            a, b, c, d = feed.entries
            self.assertEqual(feed.format, "json")
            self.assertTrue(feed.more)
            self.assertEqual(a.published, "2020-02-29")
            self.assertEqual(a.fields, {
                "summary": "Preliminary", "text": "7 < 8", "html": "Revised > 6",
            })
            self.assertEqual(b.url, "https://example.org/ext")
            self.assertTrue(b.bad_date)
            self.assertEqual(b.date_kind, "updated")
            self.assertEqual((c.url, c.title, d.url), ("", "", ""))

    def test_metadata_defaults_and_invalid_days(self):
        self.assertEqual(day("2024-02-29"), "2024-02-29")
        for value in ("1900-02-29", "2024-02-30", "not a day", {}, "2024-06-25T77:30:00"):
            self.assertEqual(day(value), "")
        self.assertEqual(html_text("x<br />y<br>z"), "x y z")

    def test_legacy_xml_encodings_require_a_supported_declaration(self):
        for encoding, label, title in (
            ("gb18030", "GB2312", "月球探测"),
            ("gbk", "GBK", "嫦娥六号"),
            ("big5", "Big5", "月球探測"),
            ("cp932", "Shift_JIS", "月面探査"),
            ("euc_jp", "EUC-JP", "探査機"),
            ("cp1252", "Windows-1252", "Données d’été"),
        ):
            text = (f'<?xml version="1.0" encoding="{label}"?>'
                    f'<rss><channel><item><title>{title}</title></item></channel></rss>')
            with self.subTest(label=label):
                feed = parse_feed(text.encode(encoding))
                self.assertEqual(feed.entries[0].title, title)
                self.assertNotEqual(feed.encoding, "utf-8")
                # MCP has already decoded Unicode strings from upstream readers.
                self.assertEqual(parse_feed(text.encode("utf-8")).entries[0].title, title)
        raw = "<rss><channel><title>月球探测</title></channel></rss>".encode("gbk")
        for prefix in (b"", b'<?xml version="1.0" encoding="base64"?>'):
            with self.assertRaisesRegex(FeedError, "unsupported_encoding"):
                parse_feed(prefix + raw)

    def test_partial_feeds_and_non_feed_inputs_are_distinct(self):
        self.assertEqual(parse_feed(b"<rss><channel/></rss>").total, 0)
        self.assertEqual(parse_feed(feed_json([])).entries, [])
        rows = [{"title": "one"}] * (MAX_ENTRIES + 7)
        feed = parse_feed(feed_json(rows))
        self.assertEqual(len(feed.entries), MAX_ENTRIES)
        self.assertEqual(feed.total, MAX_ENTRIES + 7)
        for value in (
            b"{}", b"{bad}", b"\xff", b"<rss/>", b"<html/>", b"", b"\0x",
            b"<!DOCTYPE rss><rss><channel/></rss>", b"x" * (MAX_BYTES + 1),
            feed_json([], version="future"), feed_json("wrong"),
        ):
            with self.assertRaises(FeedError):
                parse_feed(value)

    def test_source_order_and_repeated_items_are_never_collapsed(self):
        items = [{"url": "https://example.org/shared", "title": name} for name in ("A", "A", "B")]
        feed = parse_feed(b"\xef\xbb\xbf" + feed_json(items))
        self.assertEqual([row.title for row in feed.entries], ["A", "A", "B"])

    def test_html_declaration_in_cdata_is_not_an_xml_document_type(self):
        data = b"""<rss><channel><item><description><![CDATA[
         <!DOCTYPE html><p>Wind</p>
        ]]></description></item></channel></rss>"""
        self.assertEqual(parse_feed(data).entries[0].fields, {"description": "Wind"})
        with self.assertRaisesRegex(FeedError, "unsupported_xml_declaration"):
            parse_feed(b'<!DOCTYPE rss [<!ENTITY unit "m/s">]><rss><channel/></rss>')

    def test_links_are_data_and_require_public_http_addresses(self):
        items = [{"url": value} for value in (
            "file:///home/library", "http://localhost/", "javascript:alert(1)",
            "https://example.org:bad/", "https://user:pass@example.org/private",
        )]
        self.assertFalse(any(r.url for r in parse_feed(feed_json(items)).entries))

    def test_markup_distinguishes_inline_body_links_and_secondary_navigation(self):
        text = """<p>See the <a href="/primary">Moon report</a> for details.</p>
        <nav><a href="/weather">Local weather</a></nav>
        <p aria-hidden="true">Hidden marker</p>
        <p style="display:none;">Also hidden</p><p>Next sentence.</p>"""
        items = [{"url": "https://example.net/one", "content_html": text}]
        item = parse_feed(feed_json(items)).entries[0]
        self.assertEqual(item.fields["html"], "See the Moon report for details. Next sentence.")
        self.assertEqual(item.related, (("Local weather", "https://example.net/weather"),))
        self.assertEqual(item.withheld, ())

    def test_real_discussion_of_a_redirect_function_is_still_available(self):
        item = parse_feed(feed_json([
            {"content_text": "The location.href property is one option."},
        ])).entries[0]
        self.assertIn("location.href", item.fields["text"])

    def test_xhtml_asides_are_separate_and_bounded_in_depth(self):
        extra = b'<aside><a href="https://example.org/more">More news</a></aside>'
        f = parse_feed(ATOM.replace(b"</div>", extra + b"</div>"))
        self.assertEqual(f.entries[0].related, (("More news", "https://example.org/more"),))
        with self.assertRaisesRegex(FeedError, "deep_markup"):
            html_text("<div>" * 129)

class NamespaceWhitespace(unittest.TestCase):
    def test_recover_adjacent_namespace_declarations_only_on_the_feed_root(self):
        data = RSS.replace(b'"\n     xmlns:atom=', b'"xmlns:atom=')
        parsed = parse_feed(data)
        self.assertEqual(parsed.entries, parse_feed(RSS).entries)
        self.assertEqual(parsed.namespace_spaces, 1)
        self.assertEqual(parse_feed(RSS).namespace_spaces, 0)

    def test_both_quotes_and_multiple_gaps_preserve_inner_content(self):
        data = b"""<rss xmlns:a='urn:a'xmlns:b="urn:b"xmlns:c='urn:c' version='2.0'>
        <channel><item><title><![CDATA[Prefix "xmlns:b='urn:b']]></title>
        <link>https://example.org/news</link></item></channel></rss>"""
        parsed = parse_feed(data)
        self.assertEqual(parsed.entries[0].title, """Prefix "xmlns:b='urn:b'""")
        self.assertEqual(parsed.namespace_spaces, 2)

    def test_other_invalid_markup_is_still_rejected(self):
        for text in (
            "<rss version='2.0'xmlns:a='urn:a'><channel/></rss>",
            "<rss xmlns:a='urn:a'version='2.0'><channel/></rss>",
            "<rss><channel xmlns:a='urn:a'xmlns:b='urn:b'/></rss>",
            "<rss xmlns:a='urn:a'xmlns:a='urn:b'><channel/></rss>",
            "<rss xmlns:a='urn:a'xmlns:b='urn:b'><channel>&unbound;</channel></rss>",
        ):
            with self.subTest(text=text), self.assertRaisesRegex(FeedError, "invalid_xml"):
                parse_feed(text.encode())
