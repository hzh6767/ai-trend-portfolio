"""Offline feed ingestion and comparisons. No DNS, network or local secrets."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tests.test_collections import PRIMARY, SECONDARY, sample
from tests.test_reader import RULES
from tests.test_syndication import ATOM, RSS, feed_json
from wide_web_search.cli import main
from wide_web_search.combine import combine
from wide_web_search.demo import demo, update_demo
from wide_web_search.exchange import load
from wide_web_search.feed_index import coverage, item_page
from wide_web_search.feeds import from_snapshots, read_feeds
from wide_web_search.integrity import verify
from wide_web_search.mentions import mentions
from wide_web_search.reader import read_pages
from wide_web_search.render import export
from wide_web_search.summary import page, summary
from wide_web_search.syndication import MAX_BYTES
from wide_web_search.transport import FetchError

FIRST = "https://example.org/feed.xml"


def command(*args):
    stream = io.StringIO()
    with redirect_stdout(stream):
        result = main([str(arg) for arg in args] + ["--json"])
    return result, json.loads(stream.getvalue())


class CheckFeeds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "initial"
        self.out = self.root / "next"
        self.file = self.root / "private-filename.xml"
        self.file.write_bytes(RSS)
        export(demo(), self.base)
        for name in ("public_dns", "time.sleep"):
            mock = patch("wide_web_search.reader." + name)
            mock.start()
            self.addCleanup(mock.stop)
        real_network = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("offline"))
        real_network.start()
        self.addCleanup(real_network.stop)

    def codes(self, doc):
        return {row["code"] for row in doc.audit["gaps"]}

    def test_feed_demo_runs_offline_including_date_and_url_revisions(self):
        code, data = command("demo", "--feeds", "--out", self.out)
        self.assertEqual(code, 0)
        self.assertTrue(data["demo"])
        counts = data["feed_coverage"]
        self.assertEqual((counts["examined"], counts["matched"]), (11, 5))
        self.assertEqual((counts["term_matches"], counts["unretained_matches"]), (6, 1))
        self.assertEqual(counts["partial_entries"], 1)
        _, missing = command("feed-items", self.out, "--status", "unretained")
        self.assertEqual(missing["items"][0]["rank"], 4)
        self.assertEqual(missing["items"][0]["status"], "no_url")
        self.assertEqual(command("feed-items", self.out, "--status", "partial_text")[1]["total"], 1)
        self.assertEqual((counts["additional_urls"], counts["updated_urls"]), (3, 1))
        doc = load(self.out)
        self.assertEqual(mentions(doc, "7.2 m/s", feed="F1#1")["total"], 0)
        self.assertEqual(mentions(doc, "7.2 m/s", feed="F1#2")["total"], 1)
        self.assertEqual(page(doc, feed="F1#3")["total"], 0)
        self.assertTrue(verify(self.out)["ok"])

    def test_supplied_bytes_leave_the_in_memory_input_unchanged(self):
        before = demo()
        snap = json.dumps(vars(before), sort_keys=True)
        result = from_snapshots(before, [RSS, ATOM], terms=["HF-29"])
        self.assertEqual(result.audit["feed_coverage"]["inputs"], 2)
        self.assertEqual(json.dumps(vars(before), sort_keys=True), snap)
        for invalid in (RSS, [FIRST], [], [RSS] * 9):
            with self.assertRaises(ValueError):
                from_snapshots(before, invalid)

    def test_local_snapshot_is_offline_and_keeps_failed_entries_in_order(self):
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("network")):
            doc = read_feeds(self.base, files=[self.file], terms=["7.2 m/s"])
        meta = doc.audit["feeds"][0]
        self.assertEqual(meta["counts"], {"no_match": 1, "matched": 1, "no_url": 1})
        self.assertEqual(meta["ref"], "F1")
        self.assertEqual(meta["entries"], 3)
        self.assertEqual(meta["matched"], 1)
        self.assertEqual(meta["additional_urls"], 1)
        self.assertTrue({"feed_limit", "feed_fields", "feed_skipped"} <= self.codes(doc))
        hit = doc.hits[-1]
        self.assertEqual(hit["kind"], "feed_entry")
        self.assertEqual(hit["category"], "feed")
        self.assertEqual(hit["snippet"], "Recorded wind speed 7.2 m/s.")
        self.assertEqual(hit["feed"]["field"], "content")
        self.assertEqual(hit["feed"]["sha256"], meta["sha256"])
        self.assertNotIn("quote", hit)
        self.assertEqual(mentions(doc, "7.2 m/s", feed="F1")["quoted_urls"], 0)
        self.assertEqual(mentions(doc, "7.2 m/s", feed="F1")["matched_urls"], 1)
        self.assertEqual(page(doc, feed="F1")["total"], 1)
        self.assertEqual(item_page(doc, "F1", "no_url")["items"][0]["rank"], 3)
        self.assertNotIn(self.file.name, json.dumps(doc.audit))
        self.assertNotIn("items", summary(doc)["feeds"][0])
        export(doc, self.out)
        self.assertTrue(verify(self.out)["ok"])
        self.assertEqual(doc.hits, load(self.out).hits)
        self.assertEqual(doc.audit["feeds"], load(self.out).audit["feeds"])
        self.assertTrue(verify(self.base)["ok"])

    def test_include_non_matches_as_labeled_leads_not_web_search_coverage(self):
        before = load(self.base)
        doc = read_feeds(self.base, files=[self.file], terms=["unrelated"], keep_all=True)
        self.assertEqual(doc.audit["feed_coverage"]["kept"], 2)
        self.assertEqual(doc.audit["feed_coverage"]["matched"], 0)
        self.assertEqual(doc.audit["feeds"][0]["counts"]["kept_unmatched"], 2)
        self.assertEqual(doc.audit["pending_web_queries"], before.audit["pending_web_queries"])
        self.assertEqual(doc.audit["term_coverage"], before.audit["term_coverage"])
        self.assertEqual(doc.audit["attempts"], before.audit["attempts"])
        self.assertTrue(doc.hits[-1]["metadata_only"])
        self.assertEqual(doc.hits[-1]["feed"]["terms"], [])
        self.assertEqual(page(doc, feed_change="new_url")["total"], 2)
        self.assertEqual(page(doc, feed="F1", feed_change="repeat")["total"], 0)

    def test_hit_ids_and_references_survive_joining_two_feeds_with_the_same_local_id(self):
        other = self.root / "second"
        export(update_demo(), other)
        first = read_feeds(self.base, files=[self.file], terms=["HF-29"])
        second = read_feeds(other, files=[self.file], terms=["Backlog"])
        for name, obj in [("a", first), ("b", second)]:
            export(obj, self.root / name)
        joined = combine([self.root / "a", self.root / "b"])
        self.assertEqual([log["ref"] for log in joined.audit["feeds"]], ["R1/F1", "R2/F1"])
        cards = [result["feed"] for result in joined.results if result["kind"] == "feed_entry"]
        self.assertEqual({f["ref"] for f in cards}, {"R1/F1", "R2/F1"})
        self.assertTrue(all(f["change"] == "new_url" for f in cards))
        self.assertEqual(page(joined, feed="R2/F1", batch="R1")["total"], 0)
        self.assertEqual(page(joined, feed="R2/F1", batch="R2")["total"], 1)
        self.assertEqual(page(joined, feed="R2/F1#2", batch="R2")["total"], 1)
        self.assertEqual(page(joined, feed="R2/F1 #1", batch="R2")["total"], 0)
        self.assertEqual(mentions(joined, "HF-29", feed="R2/F1")["total"], 0)
        self.assertEqual(mentions(joined, "HF-29", feed="R1/F1")["total"], 1)
        for row in item_page(joined, status="matched")["items"]:
            hit = joined.hits[row["hit_ids"][0] - 1]
            self.assertEqual(hit["url"], row["url"])
            self.assertEqual(hit["feed"]["ref"], row["feed"])
        with self.assertRaisesRegex(ValueError, "unknown feed"):
            page(joined, feed="F1")
        export(joined, self.out)
        augmented = read_feeds(self.out, files=[self.file], terms=["Backlog"])
        self.assertEqual(augmented.audit["batches"][-1]["kind"], "feeds")
        self.assertEqual(augmented.audit["feeds"][-1]["ref"], "R3/F3")
        self.assertEqual(augmented.hits[-1]["contribution"], "repeat")
        self.assertEqual(augmented.audit["feed_coverage"]["urls"], 2)
        self.assertEqual(augmented.audit["feed_coverage"]["kept"], 3)
        export(augmented, self.root / "again")
        self.assertEqual(load(self.root / "again").hits, augmented.hits)

    def test_url_deltas_recomputed_after_another_input_covers_a_feed_url(self):
        export(sample(PRIMARY), self.root / "first")
        export(sample(SECONDARY), self.root / "second")
        data = [
            {"url": "https://example.org/shared", "title": "Corrected", "content_text": "7.2 m/s"},
            {"url": "https://example.org/two", "title": "Late data"},
            {"url": "https://example.org/two", "title": "Late data"},
        ]
        self.file.write_bytes(feed_json(data))
        doc = read_feeds(self.root / "first", files=[self.file], keep_all=True)
        self.assertEqual(doc.audit["feed_coverage"]["additional_urls"], 1)
        self.assertEqual(doc.audit["feed_coverage"]["updated_urls"], 1)
        self.assertEqual(page(doc, feed_change="new_evidence")["total"], 1)
        self.assertEqual(page(doc, feed_change="new_url")["total"], 1)
        export(doc, self.out)
        joined = combine([self.out, self.root / "second"])
        self.assertEqual(joined.audit["feed_coverage"]["additional_urls"], 0)
        self.assertEqual(joined.audit["feed_coverage"]["updated_urls"], 2)
        self.assertEqual(page(joined, feed_change="new_evidence")["total"], 2)

    def test_unread_atom_body_is_flagged_even_if_a_title_matched(self):
        self.file.write_bytes(b"""<feed xmlns="http://www.w3.org/2005/Atom">
        <entry><title>Sensor</title><link href="https://example.org/x"/>
          <content src="https://example.org/extra"/></entry>
        <entry><title>Sensor</title><link href="https://example.org/y"/>
          <content type="image/png">AA==</content></entry>
        <entry><title>Sensor</title><link href="https://example.org/z"/>
          <content type="text/html; charset=utf-8">&lt;p&gt;Read&lt;/p&gt;</content></entry>
        </feed>""")
        doc = read_feeds(self.base, files=[self.file], terms=["Sensor"])
        self.assertEqual(doc.audit["feed_coverage"]["unread_entries"], 2)
        self.assertIn("feed_content", self.codes(doc))
        self.assertEqual(doc.hits[-1]["snippet"], "Read")
        self.assertEqual([r["unread_content"] for r in item_page(doc, status="unread_content")["items"]],
                         ["external", "unsupported"])
        self.assertNotIn("https://example.org/extra", json.dumps(vars(doc)))

    def test_scan_trailing_text_and_keep_separate_passages_distinct(self):
        body = ("ﬀ月" * 600 + " HF‐29 ") + ("a " * 700 + "7.2 m/s")
        self.file.write_bytes(feed_json([
            {"url": "https://example.com/w", "title": "Sensor", "content_text": body}
        ]))
        doc = read_feeds(self.base, files=[self.file], terms=["HF-29", "7.2 m/s"])
        meta = doc.audit["feeds"][0]
        self.assertEqual(meta["kept"], 1)
        self.assertEqual(meta["observations"], 2)
        self.assertEqual(meta["limited_snippets"], 0)
        for hit in doc.hits[-2:]:
            info = hit["feed"]
            self.assertEqual(hit["snippet"], body[info["start"]:info["start"] + info["length"]])
            self.assertEqual(len(info["terms"]), 1)
            self.assertLessEqual(len(hit["snippet"]), 300)
        self.assertEqual(mentions(doc, "HF-29", feed="F1", also=["7.2 m/s"])["total"], 0)
        self.assertEqual(mentions(doc, "7.2 m/s", feed="F1")["total"], 1)

    def test_exact_entry_address_keeps_same_url_revisions_separate(self):
        self.file.write_bytes(feed_json([
            {"url": "https://example.org/repeat", "title": "Reading " + str(i),
             "date_published": f"2025-06-{i:02d}"}
            for i in range(1, 11)
        ]))
        doc = read_feeds(self.base, files=[self.file], terms=["Reading"])
        export(doc, self.out)
        for addr in ("F1#1", "f1 #1"):
            _, entries = command("feed-items", self.out, "--feed", addr)
            self.assertEqual(entries["total"], 1)
            self.assertEqual(entries["items"][0]["published"], "2025-06-01")
            _, details = command("inspect", self.out, "--feed", addr)
            result = details["results"][0]
            self.assertEqual(result["observations"], 10)
            self.assertEqual(result["matching_observations"], 1)
            self.assertEqual(result["matching_hit"]["title"], "Reading 1")
            self.assertEqual(result["matching_hit"]["published"], "2025-06-01")
            self.assertEqual(mentions(doc, "Reading 10", feed=addr)["total"], 0)
        self.assertEqual(mentions(doc, "Reading 10", feed="F1#10")["total"], 1)
        for bad in ("F1#", "F1#0", "F1#01", "F1#11", "F1#1#2", "F1#-1"):
            with self.assertRaisesRegex(ValueError, "unknown feed entry"):
                page(doc, feed=bad)

    def test_strict_limits_report_which_terms_did_not_fit(self):
        terms = ["alpha", "beta", "gamma", "delta"]
        body = (" z" * 400 + " ").join(terms)
        self.file.write_bytes(feed_json([
            {"url": "https://example.org/data", "title": "Names", "content_text": body},
        ]))
        doc = read_feeds(self.base, files=[self.file], terms=terms)
        meta = doc.audit["feeds"][0]
        self.assertEqual(meta["observations"], 3)
        self.assertEqual(meta["limited_snippets"], 1)
        self.assertEqual(meta["items"][0]["unrepresented"], ["delta"])
        self.assertIn("feed_limit", self.codes(doc))
        with patch("wide_web_search.feeds.MAX_LINES", 2):
            limited = read_feeds(self.base, files=[self.file], terms=terms)
        self.assertEqual(limited.audit["feeds"][0]["counts"], {"over_limit": 1})

    def test_dates_do_not_turn_updates_into_publications(self):
        export(sample(PRIMARY, since="2024-06-01", until="2024-07-31"), self.root / "dated")
        self.file.write_bytes(ATOM)
        doc = read_feeds(self.root / "dated", files=[self.file], keep_all=True)
        self.assertEqual(page(doc, feed="F1", publication="inside")["total"], 1)
        self.assertEqual(page(doc, feed="F1", publication="unknown")["total"], 1)
        self.assertEqual(doc.hits[-1]["date_kind"], "updated")

    def test_empty_and_invalid_siblings_do_not_hide_a_valid_feed(self):
        broken = self.root / "bad"
        broken.write_bytes(b"<html/>")
        empty = self.root / "empty"
        empty.write_bytes(feed_json([]))
        big = self.root / "big"
        big.write_bytes(b"x" * (MAX_BYTES + 1))
        doc = read_feeds(self.base, files=[broken, empty, self.file, big], keep_all=True)
        logs = doc.audit["feeds"]
        self.assertEqual([r["status"] for r in logs], ["error", "empty", "checked", "error"])
        self.assertEqual(logs[-1]["reason"], "too_large")
        self.assertIn("feed_unavailable", self.codes(doc))
        self.assertEqual(doc.audit["feed_coverage"]["errors"], 2)
        self.assertEqual(doc.audit["feed_coverage"]["empty"], 1)
        self.assertEqual(doc.audit["feed_coverage"]["kept"], 2)

    def test_inconsistent_entry_numbers_or_counts_are_rejected(self):
        doc = read_feeds(self.base, files=[self.file], keep_all=True)
        logs = doc.audit["feeds"]
        logs[0]["entries"] += 1
        with self.assertRaisesRegex(ValueError, "counts"):
            coverage(logs, doc.hits)
        logs[0]["entries"] -= 1
        doc.hits[-1]["feed"]["entry"] = 200
        with self.assertRaisesRegex(ValueError, "position"):
            coverage(logs, doc.hits)
        with self.assertRaisesRegex(ValueError, "missing"):
            coverage([], doc.hits)

    def test_validate_all_explicit_inputs_before_fetching(self):
        bad = [
            "https://host.local/a", "file:///feed.xml", "https://localhost/feed",
            "http://example.org/rss", "https://example.org/rss?key=private",
            "https://example.net/data#token", "https://user:secret@example.net/feed",
            "https://example.com:9000/feed", "https://example.com/file.zip",
        ]
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("request")):
            for url in bad:
                with self.assertRaises(ValueError):
                    read_feeds(self.base, urls=[FIRST, url])
            for opts in (
                {}, {"urls": [FIRST, FIRST]}, {"urls": [FIRST], "files": [self.root]},
                {"files": [self.file] * 9}, {"urls": [FIRST], "terms": [""]},
                {"urls": [FIRST], "timeout": 31}, {"urls": [FIRST], "terms": ["x"] * 49},
            ):
                with self.assertRaises(ValueError):
                    read_feeds(self.base, **opts)
            code, data = command("feeds", self.base, "--url", FIRST, "--out", self.base)
            self.assertEqual(code, 2)
            self.assertIn("not empty", data["error"])

    def test_only_robots_and_explicit_feeds_are_fetched(self):
        second = "https://example.org/extra"
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, RSS, ATOM]) as get:
            doc = read_feeds(self.base, urls=[FIRST, second], keep_all=True)
        self.assertEqual([call.args[0].url for call in get.call_args_list],
                         ["https://example.org/robots.txt", FIRST, second])
        self.assertEqual([f["url"] for f in doc.audit["feeds"]], [FIRST, second])
        self.assertEqual(doc.audit["feed_coverage"]["kept"], 4)
        self.assertTrue(all("application/rss+xml" in c.kwargs["types"] for c in get.call_args_list[1:]))

    def test_stop_rules_and_cooldown_persist_for_related_read_commands(self):
        limited = FetchError("rate_limited", stop=True, delay=45)
        with patch("wide_web_search.reader.fetch", side_effect=[RULES, limited]) as get:
            doc = read_feeds(self.base, urls=[FIRST, "https://example.org/more"])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(doc.audit["feeds"][0]["retry_after_seconds"], 45)
        self.assertEqual(doc.audit["feeds"][1]["reason"], "host_stopped")
        export(doc, self.out)
        with patch("wide_web_search.reader.fetch", side_effect=AssertionError("stopped")):
            later = read_feeds(self.out, urls=[FIRST])
            self.assertEqual(later.audit["feeds"][-1]["reason"], "host_stopped")
            with self.assertRaisesRegex(ValueError, "stops"):
                read_pages(self.out, ["example.org"])

    def test_publisher_robots_rules_are_honored_even_for_a_list_of_feeds(self):
        with patch("wide_web_search.reader.fetch",
                   side_effect=[b"User-agent: *\nDisallow: /*.xml$\n", ATOM]) as get:
            doc = read_feeds(self.base, urls=[FIRST, "https://example.org/atom"])
        self.assertEqual(get.call_count, 2)
        one, two = doc.audit["feeds"]
        self.assertEqual(one["reason"], "robots_denied")
        self.assertEqual(two["format"], "atom")
        self.assertEqual(get.call_args.args[0].url, "https://example.org/atom")

    def test_cli_works_offline_with_an_entry_ledger_and_round_trip(self):
        code, data = command(
            "feeds", self.base, "--file", self.file, "--term", "7.2 m/s",
            "--out", self.out, "--strict",
        )
        self.assertEqual(code, 4)
        self.assertEqual(data["feeds"][0]["ref"], "F1")
        self.assertEqual(data["feed_coverage"]["matched"], 1)
        code, selected = command("inspect", self.out, "--feed", "F1", "--feed-change", "new_url")
        self.assertEqual((code, selected["total"]), (0, 1))
        result = selected["results"][0]
        hit = result["matching_hit"]
        self.assertEqual(hit["feed"]["entry"], 1)
        _, by_id = command("inspect", self.out, "--id", result["id"], "--feed", "F1")
        self.assertEqual(by_id["observations"][0]["id"], hit["hit_id"])
        _, mentions_ = command("mentions", self.out, "7.2 m/s", "--feed", "F1")
        self.assertEqual(mentions_["observations"][0]["feed"]["ref"], "F1")
        self.assertEqual(mentions_["observations"][0]["fields"][0]["locator"], "F1 #1 · content")
        _, items = command("feed-items", self.out, "--feed", "F1", "--top", 1)
        self.assertEqual(items["total"], 3)
        self.assertEqual(items["next_offset"], 1)
        self.assertEqual(items["items"][0]["result_ids"], [result["id"]])
        _, items = command("feed-items", self.out, "--status", "no_match")
        self.assertEqual([i["rank"] for i in items["items"]], [2])
        self.assertIsNone(items["next_offset"])
        self.assertEqual(command("feed-items", self.out, "--feed", "F2")[0], 2)
        self.assertEqual(command("feed-items", self.out, "--offset", -1)[0], 2)
        self.assertEqual(command("feed-items", self.out, "--top", 101)[0], 2)
        _, rebuilt = command("rebuild", self.out, "--out", self.root / "copy")
        self.assertEqual(rebuilt["feed_coverage"], data["feed_coverage"])
        self.assertTrue(verify(self.root / "copy")["ok"])

    def test_unchanged_record_is_a_repeat_even_if_positions_and_numbers_move(self):
        first = read_feeds(self.base, files=[self.file], terms=["Backlog"])
        export(first, self.out)
        new_rss = RSS.replace(b"<title>New wind sensor</title>", b"<title>New</title>")
        self.file.write_bytes(new_rss)
        other = self.root / "other"
        export(update_demo(), other)
        combined = self.root / "combined"
        export(combine([self.out, other]), combined)
        # Insert an unrelated item to move the matching title from #2 to #3.
        moved = new_rss.replace(b"<item>", b"<item><title>Other</title></item><item>", 1)
        self.file.write_bytes(moved)
        again = read_feeds(combined, files=[self.file], terms=["Backlog"])
        self.assertEqual(again.hits[-1]["rank"], 3)
        self.assertEqual(again.hits[-1]["contribution"], "repeat")
        self.file.write_bytes(moved.replace(b"Backlog", b"Backlog corrected"))
        revised = read_feeds(combined, files=[self.file], terms=["Backlog"])
        self.assertEqual(revised.hits[-1]["contribution"], "new_evidence")

    def test_recommendations_are_separate_from_the_article_in_all_modes(self):
        story = """<p>The rover returned to duty on Mars.</p>
        <section class="news-related-articles">
          <a href="/moon"><h3>Lunar mission update</h3></a>
          <a href="/moon2">Lunar science</a>
        </section><footer>Subscribe now.</footer>"""
        self.file.write_bytes(feed_json([
            {"title": "Rover", "url": "https://example.org/rover", "content_html": story},
        ]))
        direct = read_feeds(self.base, files=[self.file], terms=["lunar"])
        self.assertIn("feed_related", self.codes(direct))
        self.assertEqual(direct.audit["feed_coverage"]["kept"], 0)
        row = item_page(direct, status="related_only")["items"][0]
        self.assertEqual(row["matched"], [])
        self.assertEqual(row["hit_ids"], [])
        self.assertEqual([r["url"] for r in row["related"]],
                         ["https://example.org/moon", "https://example.org/moon2"])
        self.assertEqual(row["related"][0]["text"], "Lunar mission update")
        self.assertEqual(row["related"][0]["matched"], ["lunar"])
        full = read_feeds(self.base, files=[self.file], terms=["lunar"], keep_all=True)
        self.assertEqual(full.audit["feed_coverage"]["kept"], 1)
        self.assertEqual(full.audit["feed_coverage"]["matched"], 0)
        self.assertEqual(full.hits[-1]["snippet"], "The rover returned to duty on Mars.")
        self.assertEqual(mentions(full, "lunar", feed="F1")["total"], 0)
        self.assertEqual(mentions(full, "Mars", feed="F1")["total"], 1)

    def test_redirect_text_is_counted_and_not_used_as_a_snippet(self):
        stub = """setTimeout("redirect()", 3); function redirect(){ location.href='https://example.org/p"""
        self.file.write_bytes(feed_json([
            {"title": "Lunar test", "url": "https://example.org/r", "summary": stub},
        ]))
        doc = read_feeds(self.base, files=[self.file], terms=["lunar"])
        self.assertEqual(doc.audit["feed_coverage"]["withheld_entries"], 1)
        self.assertIn("feed_withheld", self.codes(doc))
        self.assertTrue(doc.hits[-1]["metadata_only"])
        self.assertEqual(doc.hits[-1]["title"], "Lunar test")
        self.assertEqual(doc.hits[-1]["snippet"], "")
        self.assertNotIn("location.href", json.dumps([doc.audit, doc.hits]))
        self.assertEqual(item_page(doc)["items"][0]["withheld"], ["summary"])

    def test_more_than_five_related_references_are_reported(self):
        links = "".join(f'<a href="/post/{i}">Lunar {i}</a>' for i in range(9))
        self.file.write_bytes(feed_json([
            {"title": "Rover", "url": "https://example.org/r", "content_html": f"<aside>{links}</aside>"},
        ]))
        doc = read_feeds(self.base, files=[self.file], terms=["lunar"])
        self.assertIn("feed_limit", self.codes(doc))
        self.assertEqual(doc.audit["feed_coverage"]["omitted_related"], 4)
        self.assertEqual(len(item_page(doc)["items"][0]["related"]), 5)
