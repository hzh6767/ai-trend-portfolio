"""Publisher sitemap discovery, article selection and continuation."""

from tests.test_explore import HOME, HOST, OTHER, PublisherCase
from tests.test_reader import RULES
from tests.test_sitemaps import index
from wide_web_search.demo import demo
from wide_web_search.exchange import load
from wide_web_search.explore import PublisherPlan, explore
from wide_web_search.render import export
from wide_web_search.sitemap_index import item_page
from wide_web_search.sitemaps import from_snapshots, read_sitemaps

ROBOTS = HOME + "robots.txt"


class PublisherSitemaps(PublisherCase):
    def test_exact_paths_survive_automatic_rounds_and_a_saved_checkpoint(self):
        paths = [
            "new%20map.xml",
            "section%2F01.xml",
            "section/01.xml",
            "v%231.xml",
            "edition%3F1.xml",
            "v%2520.xml",
        ]
        maps = [HOME + path for path in paths]
        self.files[ROBOTS] = RULES + b"".join(f"Sitemap: {url}\n".encode() for url in maps)
        self.files[HOME] = b"<main></main>"
        articles = [HOME + f"moon-report-{i}" for i in range(len(maps))]
        requests = []
        for url, article in zip(maps, articles, strict=True):
            self.files[url] = article.encode()
            self.files[article] = b"<p>The Moon report is available.</p>"
            requests.extend([url, article])

        def checkpoint(number, doc):
            if number == 2:
                export(doc, self.out)

        plan = PublisherPlan([HOST], ["Moon"], map_files=1, read_pages=1, rounds=8)
        result = explore(demo(), plan, checkpoint=checkpoint)
        self.assertEqual(result.audit["sitemap_checks"][0]["roots"], maps)
        self.assertEqual([row["url"] for row in result.audit["reads"]], articles)
        self.assertEqual(self.calls, [ROBOTS, HOME, *requests])
        self.assertEqual(result.audit["explorations"][-1]["sequence"]["reason"], "queue_empty")

        self.calls.clear()
        saved = load(self.out, require_manifest=True)
        queue = item_page(saved, queue=True)["items"]
        self.assertEqual([row["url"] for row in queue], maps[2:])
        resumed = explore(saved, plan)
        self.assertEqual(self.calls, [ROBOTS, *requests[4:]])
        self.assertEqual([row["url"] for row in resumed.audit["reads"]], articles)
        self.assertEqual(resumed.audit["sitemap_coverage"]["pending_maps"], 0)

    def test_declarations_still_require_exact_public_urls_and_robots_permission(self):
        blocked = HOME + "restricted%20map.xml"
        allowed = HOME + "valid%23map.xml"
        self.files[ROBOTS] = (
            f"User-agent: *\nDisallow: /restricted%20map.xml\n"
            f"Sitemap: {blocked}\n"
            f"  sItEmAp : {allowed}   # a comment\n"
            f"Sitemap: {allowed}\n"
            f"Sitemap: {HOME}map.xml?token=secret\n"
            f"Sitemap: https://other.test/map.xml\n"
            f"Sitemap: http://{HOST}/map.xml\n"
            f"Sitemap: https://me@{HOST}/map.xml\n"
        ).encode()
        self.files[allowed] = b"<urlset/>"
        result = read_sitemaps(self.base, hosts=[HOST], terms=["Moon"])
        check = result.audit["sitemap_checks"][0]
        self.assertEqual((check["declared"], check["withheld"], check["duplicates"]), (7, 4, 1))
        self.assertEqual(check["roots"], [blocked, allowed])
        self.assertEqual(result.audit["sitemaps"][0]["reason"], "robots_denied")
        self.assertEqual(self.calls, [ROBOTS, allowed])

    def test_rejected_child_cannot_hide_another_publishers_own_article(self):
        article, unlisted = HOME + "moon1", HOME + "moon2"
        offline, pending = HOME + "moon3", HOME + "moon4"
        base = from_snapshots(
            demo(),
            [
                (f"https://{OTHER}/snapshot.xml", index(article, unlisted)),
                (HOME + "snapshot.xml", index(offline)),
            ],
            terms=["Moon"],
        )
        self.assertFalse(self.calls)
        self.files[HOME] = b"""<main>
            <a href="/moon1">Moon news</a>
            <a href="/moon3">Moon archive</a>
            <a href="/moon4">Moon index</a></main>"""
        self.files[HOME + "index.xml"] = index(pending)
        result = explore(base, PublisherPlan([HOST], ["Moon"], map_files=1, read_pages=3))

        # The homepage independently supplied the article. Neither snapshot
        # schedules a request, and real sitemap children are not article pages.
        self.assertEqual(self.calls, [ROBOTS, HOME, HOME + "index.xml", article])
        self.assertEqual(result.audit["reads"][0]["status"], "read")
        self.assertEqual(result.audit["explorations"][-1]["discovery_paths_excluded"], 2)
        self.assertEqual(item_page(result, status="offline")["items"][0]["url"], offline)
        self.assertEqual([r["url"] for r in item_page(result, queue=True)["items"]], [pending])
