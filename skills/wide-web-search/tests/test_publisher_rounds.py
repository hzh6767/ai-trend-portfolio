"""Automatic publisher passes use the first pass's authority and request pacing."""

import copy
from dataclasses import replace
from unittest.mock import patch
from urllib.parse import urlsplit

from tests.test_explore import HOME, HOST, OTHER, PublisherCase
from tests.test_feeds import command
from wide_web_search.demo import demo
from wide_web_search.engine import search
from wide_web_search.exchange import load
from wide_web_search.explore import PublisherPlan, explore
from wide_web_search.integrity import verify
from wide_web_search.transport import FetchError


class Rounds(PublisherCase):
    def plan(self, **kwargs):
        return replace(PublisherPlan([HOST], ["Moon", "eclipse", "archive"], 1, 2, rounds=8), **kwargs)

    def test_automatic_and_manual_passes_reach_identical_articles(self):
        base = demo()
        snapshot = copy.deepcopy(base)
        checkpoints = []
        done = explore(base, self.plan(), checkpoint=lambda n, doc: checkpoints.append((n, doc)))
        self.assertEqual(base, snapshot)
        self.assertEqual(len(self.calls), len(set(self.calls)))
        self.assertEqual(len(self.calls), 17)
        self.assertEqual(len(done.audit["reads"]), 9)
        log = done.audit["explorations"]
        self.assertEqual(len(log), 5)
        self.assertEqual([n for n, _ in checkpoints], [1, 2, 3, 4])
        for i, doc in checkpoints:
            self.assertEqual(len(doc.audit["explorations"]), i)
            self.assertEqual(doc.audit["explorations"], log[:i])
            self.assertEqual(log[i-1]["sequence"]["reason"], "continue")
        self.assertEqual([r["sequence"]["round_requests"] for r in log], [7, 4, 3, 2, 1])
        self.assertEqual([r["sequence"]["total_requests"] for r in log], [7, 11, 14, 16, 17])
        self.assertEqual([r["by_host"][0]["policy_checked"] for r in log], [True] + [False]*4)
        final = log[-1]["sequence"]
        self.assertEqual(final["reason"], "queue_empty")
        self.assertEqual(final["new_urls"], len(done.results) - len(base.results))
        self.assertEqual(final["new_observations"], len(done.hits) - len(base.hits))
        self.assertLessEqual(final["total_requests"], final["request_bound"])
        self.calls.clear()
        manual = base
        for _ in log:
            manual = explore(manual, self.plan(rounds=1))
        self.assertEqual(len(self.calls), final["total_requests"] + len(log) - 1)
        self.assertEqual([r["url"] for r in manual.audit["reads"]], [r["url"] for r in done.audit["reads"]])
        self.assertEqual(manual.audit["exploration_coverage"], done.audit["exploration_coverage"])

    def test_one_round_preserves_default_and_never_creates_an_intermediate_report(self):
        with patch("wide_web_search.cli.search", side_effect=AssertionError):
            code, result = command("explore", "--from", self.base, "--publisher", HOST,
                                   "--term", "Moon", "--read-pages", 1, "--map-files", 1, "--out", self.out)
        self.assertEqual(code, 0)
        self.assertNotIn("sequence", result["exploration"])
        self.assertEqual(result["exploration_count"], 1)
        self.assertFalse((self.out/"rounds").exists())

    def test_round_limit_and_reuse_verified_checkpoints(self):
        options = ["--publisher", HOST, "--map-files", 1, "--read-pages", 2, "--publisher-rounds", 3]
        with patch("wide_web_search.cli.search", side_effect=AssertionError):
            code, out = command("explore", "--from", self.base, *options, "--term", "Moon", "--out", self.out)
            self.assertEqual(code, 0)
            seq = out["exploration"]["sequence"]
            self.assertEqual(seq["reason"], "round_limit")
            self.assertEqual(seq["round"], 3)
            self.assertEqual(seq["total_requests"], len(self.calls))
            first, second = [self.out/"rounds"/n for n in ("01", "02")]
            self.assertEqual(sorted((self.out/"rounds").iterdir()), [first, second])
            for folder in (first, second, self.out):
                self.assertTrue(verify(folder)["ok"])
            snapshot = (second/"manifest.json").read_bytes()
            recorded = load(second)
            self.calls.clear()
            code, preview = command("plan", "--from", second, *options)
            self.assertEqual(code, 0)
            self.assertFalse(self.calls)
            self.assertEqual(preview["provider_requests"], 0)
            self.assertEqual(preview["publisher_plan"]["rounds"], 3)
            self.assertEqual(preview["publisher_plan"]["request_bound"], seq["request_bound"])
            code, final = command("explore", "--from", second, *options, "--out", self.root/"more")
            self.assertEqual(code, 0)
            self.assertEqual(final["exploration"]["sequence"]["reason"], "queue_empty")
            self.assertNotIn(HOME, self.calls)
            self.assertNotIn(HOME+"index.xml", self.calls)
            self.assertFalse({r["url"] for r in recorded.audit["reads"]}.intersection(self.calls))
            self.assertEqual((second/"manifest.json").read_bytes(), snapshot)

    def test_only_one_provider_search_and_one_policy_per_host(self):
        issued = []

        def fake(spec, timeout):
            issued.append(spec.url)
            return b'{"hits":[],"nbPages":0}'

        def run(*args, **kwargs):
            return search(*args, **kwargs, fetcher=fake)

        with patch("wide_web_search.cli.search", side_effect=run) as start:
            code, info = command(
                "explore", "Moon", "--sources", "hn", "--budget", 1, "--publisher", HOST,
                "--publisher", OTHER, "--map-files", 2, "--read-pages", 4, "--publisher-rounds", 8,
                "--out", self.out,
            )
        self.assertEqual(code, 0)
        self.assertEqual(start.call_count, 1)
        self.assertEqual(len(issued), 1)
        self.assertTrue(verify(self.out/"providers")["ok"])
        self.assertEqual(info["exploration"]["sequence"]["total_requests"], len(self.calls))
        self.assertEqual(len(self.calls), len(set(self.calls)))
        self.assertEqual(len(self.calls), 34)
        self.assertEqual({urlsplit(u).hostname for u in self.calls}, {HOST, OTHER})

    def test_stopped_publisher_is_never_reopened_while_the_other_makes_progress(self):
        self.files[HOME+"a.xml"] = FetchError("rate_limited", stop=True, delay=120)
        result = explore(demo(), self.plan(hosts=[HOST, OTHER]))
        self.assertEqual([u for u in self.calls if urlsplit(u).hostname == HOST],
                         [HOME+"robots.txt", HOME, HOME+"a.xml"])
        self.assertEqual(len(result.audit["reads"]), 9)
        runs = result.audit["explorations"]
        self.assertTrue(all(r["by_host"][0]["stopped"] for r in runs))
        self.assertEqual(runs[-1]["by_host"][1]["next_step"], "queue_empty")
        self.assertEqual(runs[-1]["sequence"]["reason"], "stopped")
        self.assertTrue(all(r["by_host"][0]["content_requests"] == 0 for r in runs[1:]))
        self.calls.clear()
        after = explore(result, self.plan(hosts=[HOST, OTHER]))
        self.assertFalse(self.calls)
        self.assertEqual(after.audit["explorations"][-1]["sequence"]["total_requests"], 0)

    def test_disabled_and_full_queues_do_not_loop(self):
        self.files[HOME] = b'<main><a href="/moon1">Moon news</a></main>'
        held = explore(demo(), self.plan(map_files=0, read_pages=0))
        log = held.audit["explorations"]
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["sequence"]["reason"], "stage_disabled")
        self.calls.clear()
        with patch("wide_web_search.explore.MAX_LINES", 3):
            after = explore(held, self.plan(map_files=0))
        self.assertEqual(after.audit["explorations"][-1]["sequence"]["reason"], "storage_limit")
        self.assertFalse(self.calls)

    def test_unchanged_queue_does_not_spend_remaining_rounds(self):
        self.files[HOME] = b'<main><a href="/moon1">Moon news</a></main>'
        held = explore(demo(), self.plan(map_files=0, read_pages=0))
        with patch("wide_web_search.explore.collect_pages", side_effect=lambda doc, *_a, **_k: doc):
            after = explore(held, self.plan(map_files=0))
        seq = after.audit["explorations"][-1]["sequence"]
        self.assertEqual((seq["reason"], seq["round"], seq["total_requests"]), ("no_progress", 1, 0))

    def test_round_limits_checked_before_any_disk_or_provider_work(self):
        for item in [True, False, "3", -1, 0, 1.5, 9]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.plan(rounds=item)
        with patch("wide_web_search.cli.search", side_effect=AssertionError):
            for args in (["--publisher-rounds", 2], ["--publisher", HOST, "--publisher-rounds", 9]):
                code, _ = command("plan", "Moon", *args)
                self.assertEqual(code, 2)
            code, _ = command("explore", "Moon", "--publisher", HOST, "--publisher-rounds", 0,
                              "--out", self.out)
            self.assertEqual(code, 2)
        self.assertFalse(self.calls)
        self.assertFalse(self.out.exists())

    def test_offline_round_demo_finishes_when_it_runs_out_of_known_links(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError):
            code, report = command("demo", "--publisher-rounds", 5, "--out", self.out)
        self.assertEqual(code, 0)
        self.assertFalse(self.calls)
        self.assertEqual(report["exploration_count"], 3)
        self.assertEqual(report["exploration"]["sequence"]["reason"], "queue_empty")
        self.assertEqual(report["exploration_coverage"]["quoted_pages"], 4)
        self.assertTrue(verify(self.out)["ok"])

    def test_interrupt_leaves_a_standalone_report_and_the_input_intact(self):
        before = (self.base/"manifest.json").read_bytes()
        def fail_on_next(label):
            if label == "round 2/3":
                raise KeyboardInterrupt

        def save(number, doc):
            from wide_web_search.render import export

            export(doc, self.out/str(number))

        with self.assertRaises(KeyboardInterrupt):
            explore(load(self.base), self.plan(rounds=3), progress=fail_on_next, checkpoint=save)
        self.assertEqual((self.base/"manifest.json").read_bytes(), before)
        self.assertTrue(verify(self.out/"1")["ok"])
        previous = load(self.out/"1", require_manifest=True)
        self.calls.clear()
        complete = explore(previous, self.plan())
        self.assertEqual(len(complete.audit["reads"]), 9)
        self.assertNotIn(HOME, self.calls)
        self.assertFalse({r["url"] for r in previous.audit["reads"]}.intersection(self.calls))
