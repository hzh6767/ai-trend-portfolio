"""Small offline illustration. All observations and URLs are synthetic."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from .analysis import analyze
from .catalog import settings
from .engine import search
from .transport import FetchError


def demo():
    cfg = settings(
        "海风观测站",
        details=["采样点", "2025-07-03", "风速", "更正"],
        budget=4,
        mode="quick",
        sources=["duckduckgo", "hn", "wikipedia", "google-news"],
        retries=0,
    )

    def fixture(spec, timeout):
        if spec.url.startswith("https://html.duckduckgo.com/"):
            return """
            <a class="result__a" href="https://example.org/wind?utm_source=demo">海风观测站年度记录</a>
            <a class="result__snippet">演示摘要，记录 2025年7月3日的采样点变化。</a>
            <a class="result__a" href="https://example.net/review">海风观测站年度记录</a>
            <a class="result__snippet">演示摘要，原文提到 7月3日的风速，未说明年份。</a>
            """.encode()
        if spec.url.startswith("https://hn.algolia.com/"):
            return json.dumps(
                {
                    "hits": [
                        {
                            "url": "https://example.org/wind",
                            "title": "海风观测站原始数据",
                            "created_at": "2025-07-03T00:00:00Z",
                        }
                    ],
                    "nbPages": 1,
                }
            ).encode()
        if ".wikipedia.org/" in spec.url:
            return b'{"batchcomplete":true}'
        raise FetchError("demo_rate_limit", stop=True)

    doc = analyze(search(cfg, fetcher=fixture))
    doc.audit["demo"] = True
    return doc


def discovery_demo():
    """Exercise the same scheduler, parser, follow-up and ranking path without a network."""
    cfg = settings("海风观测站", budget=3, pages=1, sources=["hn"], retries=0)
    examples = {
        cfg.topic: [
            ("observation", "海风观测站 HF-27", "2025年7月3日，读数为 6.5 m/s。"),
        ],
        '海风观测站 "HF-27"': [
            ("observation?utm_source=copy", "海风观测站 HF-27", "同一原始记录。"),
            ("appendix", "海风观测站附录", "记录 HF-27 和 HF-29 使用不同仪器。"),
            ("different", "其他项目 HF-27", "同一编号，另一项目。"),
            ("directory", "海风观测站目录", "未写出该编号。"),
        ],
        '海风观测站 "6.5m/s"': [
            ("appendix2", "海风观测站读数", "附表中的写法为 6,5 m/s。"),
        ],
    }

    def fixture(spec, timeout):
        term = parse_qs(urlsplit(spec.url).query)["query"][0]
        items = [
            {"title": title, "story_text": text, "url": "https://example.org/" + path}
            for path, title, text in examples.get(term, [])
        ]
        return json.dumps({"hits": items, "nbPages": 1}).encode()

    doc = analyze(search(cfg, fetcher=fixture))
    doc.audit["demo"] = True
    return doc


def update_demo():
    """A second independent search with a correction, a repeat and a new URL."""
    cfg = settings(
        "海风观测站", sources=["hn"], mode="quick", budget=1, retries=0,
        details=["仪器", "7.2 m/s"],
    )
    examples = [
        ("observation?utm_source=update", "海风观测站 HF-27", "更正公告，读数改为 7.2 m/s。"),
        ("appendix", "海风观测站附录", "记录 HF-27 和 HF-29 使用不同仪器。"),
        ("notice", "海风观测站校准通知", "仪器 HF-27 已于 2025年7月4日完成校准。"),
    ]

    def fixture(spec, timeout):
        items = [
            {"title": title, "story_text": text, "url": "https://example.org/" + path}
            for path, title, text in examples
        ]
        return json.dumps({"hits": items, "nbPages": 1}).encode()

    doc = analyze(search(cfg, fetcher=fixture))
    doc.audit["demo"] = True
    return doc


def calendar_demo():
    """A leap-day correction and a submission date that differs from publication."""
    cfg = settings(
        "海风观测站", sources=["crossref", "hn"], mode="quick", pages=1, retries=0,
        since="2024-01-20", until="2024-03-08", date_windows="month", budget=8,
    )

    def paper(key, title, *parts):
        return {
            "title": ["海风观测站 " + title],
            "URL": "https://example.org/" + key,
            "published": {"date-parts": [parts]},
        }

    first = paper("measurement", "HF-27 初报，读数 6.5 m/s", 2024, 2, 2)
    papers = {
        0: [paper("archive", "2023 年度观测手册", 2023, 12, 29), first],
        1: [],
        2: [first, paper("correction", "HF-27 更正，读数 7.2 m/s", 2024, 2, 29)],
        # A service may return a date outside its requested filter. Keep it.
        3: [paper("annual", "设备校准汇总", 2024, 4, 1)],
    }
    stories = {
        0: [("measurement", "2 月初报讨论", "2024-03-01")],
        1: [("notebook", "仪器编号 HF-27", "2024-01-21")],
        2: [],
        3: [("measurement", "2 月初报讨论，补注 HF-27 仪器编号", "2024-03-01")],
    }

    def fixture(spec, timeout):
        url = urlsplit(spec.url)
        args = parse_qs(url.query)
        month = 0
        if url.hostname == "api.crossref.org":
            if "filter" in args:
                day = args["filter"][0].split(",")[0].split(":")[1]
                month = int(day[5:7])
            items = papers[month]
            return json.dumps({"message": {"items": items, "total-results": len(items)}}).encode()
        if url.hostname != "hn.algolia.com":
            raise ValueError("unexpected demo request")
        if "numericFilters" in args:
            stamp = int(args["numericFilters"][0].split(",")[0].split(">=")[1])
            month = datetime.fromtimestamp(stamp, timezone.utc).month
        items = [
            {
                "url": "https://example.org/" + key, "title": "海风观测站 " + title,
                "created_at": day + "T00:00:00Z",
            }
            for key, title, day in stories[month]
        ]
        return json.dumps({"hits": items, "nbPages": 1}).encode()

    doc = analyze(search(cfg, fetcher=fixture))
    doc.audit["demo"] = True
    return doc


def feed_demo():
    """Two offline publisher snapshots, including a correction at an existing URL."""
    from .feeds import from_snapshots

    url = "https://example.org/wind"
    items = [
        {"url": url, "title": "海风观测站首报", "content_text": "仪器 HF-27 的读数为 6.5 m/s。",
         "date_published": "2025-07-03T13:00:00+08:00"},
        {"url": url, "title": "海风观测站更正", "content_text": "同一仪器的读数更正为 7.2 m/s。",
         "date_published": "2025-07-04T10:00:00+08:00"},
        {"url": "https://example.org/clouds", "title": "云量观测",
         "content_html": '<p>本周多云。</p><aside><a href="/wind">海风观测站首报</a></aside>'},
        {"title": "未附网址的风速记录", "content_text": "该条目应回到原始订阅源核查。"},
        {"url": "https://example.org/maintenance", "title": "维护通知"},
        {"url": "https://example.org/empty"},
        {"url": "https://example.org/pier", "title": "海风观测站采样点变更",
         "date_modified": "2025-07-05T05:00:00Z"},
        {"url": "https://example.org/birds", "title": "候鸟迁徙"},
        {"url": "https://example.org/tide", "title": "潮汐时间表"},
        {"url": "https://example.org/data", "title": "海风观测站数据下载"},
    ]
    bulletin = json.dumps({
        "version": "https://jsonfeed.org/version/1.1", "title": "海岸通讯（演示）",
        "items": [dict(row, id=f"notice-{i}") for i, row in enumerate(items, 1)],
    }, ensure_ascii=False).encode()
    archive = (
        '<rss version="2.0"><channel><title>校准档案（演示）</title>'
        '<link>https://example.net/</link><description>演示数据</description>'
        '<item><title>HF-27 附表</title><link>https://example.net/table</link>'
        '<description>' + '校准记录。' * 80 + '海风观测站仪器的最后一次校准在七月。</description>'
        '<pubDate>Sun, 06 Jul 2025 08:00:00 GMT</pubDate></item></channel></rss>'
    ).encode()
    return from_snapshots(demo(), [bulletin, archive])


def headline_demo():
    """Two static publisher pages. Only one URL is missing from the feed demo."""
    from .analysis import assemble
    from .headlines import collect
    from .model import utc

    doc = feed_demo()
    cfg = settings(**doc.audit["settings"])
    front = """<!doctype html><html lang="zh">
    <nav><a href="/archive">海风观测站往期报道</a></nav>
    <main>
      <a href="/wind">海风观测站首报与更正</a>
      <a href="/data">海风观测站完整数据</a>
      <a href="https://example.net/chart">海风观测站风速图</a>
      <a href="/find?q=wind">海风观测站搜索结果</a>
      <a href="/unrelated">海洋颜色专题</a>
      <a href="/private" hidden>海风观测站旧版</a>
      <a href="/draft" rel="nofollow">海风观测站草稿</a>
      <a href="/support"></a>
      <a href="/instrument"><img alt="海风观测站仪器校准说明"></a>
    </main></html>"""
    updates = '<a href="/data" aria-label="海风观测站数据集">下载<img alt="风速测量曲线"></a>'
    logs, hits = collect(doc, cfg, [
        ("demo", "https://example.org/news/", front.encode()),
        ("demo", "https://example.org/updates/", updates.encode()),
    ], ["海风观测站", "风速"], 0)
    return assemble(cfg, {**doc.audit, "headlines": logs, "headlines_at": utc()}, [*doc.hits, *hits])


def sitemap_demo():
    """A fictional archive complements the feed and front-page fixtures without networking."""
    import gzip

    from .sitemaps import from_snapshots

    root = "https://example.org/"
    entries = [
        ("calibration", "海风观测站标定补遗"),
        ("wildlife", "迁徙记录"),
        ("wind", "海风观测站更正"),
        ("data", "海风观测站数据集"),
        ("pier", "海风观测站采样点变更"),
        ("instrument", "海风观测站仪器校准说明"),
        ("weather?q=wind", "海风观测站栏目搜索"),
        ("calendar.pdf", "海风观测站值班表"),
        ("forecast", "海上能见度"),
        ("archive", "海风观测站历史图册"),
    ]
    articles = [
        f"<url><loc>{root}{path}</loc><lastmod>2025-06-20 10:04:48</lastmod>"
        f"<news:news><news:title>{title}</news:title>"
        "<news:publication_date>2025-06-18T14:30:00+08:00</news:publication_date>"
        "</news:news></url>"
        for path, title in entries
    ]
    archive = (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">'
        + "".join(articles) + "</urlset>"
    )
    listing = (
        f"<sitemapindex><sitemap><loc>{root}earlier.xml.gz</loc></sitemap>"
        "<sitemap><loc>https://example.net/other.xml</loc></sitemap></sitemapindex>"
    )
    paths = f"{root}observations/风速-历史记录\n{root}sea-level\n"
    return from_snapshots(headline_demo(), [
        (root + "news.xml", archive.encode()), (root + "index.xml", listing.encode()),
        (root + "paths.txt.gz", gzip.compress(paths.encode(), mtime=0)),
    ], terms=["海风观测站", "风速"])


def exploration_demo(rounds=None):
    """Manual or automatic passes on a fictional site using only in-memory files."""
    from collections import Counter

    from .explore import PublisherPlan, explore

    host = "example.org"
    root = f"https://{host}/"
    files = {
        root: """<html><head>
        <link rel="alternate" type="application/rss+xml" href="/short.xml">
        </head><body><main>
        <a href="/wind">海风观测站每日风速</a>
        <a href="/notice">风速更正说明</a>
        <a href="/equipment">HF-99 新设备</a>
        </main></body></html>""",
        root + "short.xml": f"""<rss version="2.0"><channel><title>站内快讯</title>
        <item><title>海风观测站复核进度</title><link>{root}log</link>
        <description>请查看采样月报。</description></item></channel></rss>""",
        root + "index.xml": f"""<sitemapindex><sitemap>
        <loc>{root}archive.xml</loc></sitemap></sitemapindex>""",
        root + "archive.xml": f"""<urlset xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
        <url><loc>{root}calibration</loc><news:news>
        <news:title>HF-27 校准原表</news:title></news:news></url>
        <url><loc>{root}notice</loc><news:news>
        <news:title>海风观测站更正</news:title></news:news></url></urlset>""",
        root + "notice": """<title>海风观测站公告</title><article>
        <p>7 月份的风速记录已更正，请使用校准表中的读数。</p>
        <p>本次复核涉及编号为 HF-27 的仪器。</p></article>""",
        root + "wind": """<title>海风观测站日报</title>
        <p>2025年7月3日，海风观测站记录了当天的平均风速。</p>""",
        root + "equipment": "<p>本页正在整理。</p>",
        root + "log": "<p>海风观测站本月共复核三份记录。</p>",
        root + "calibration": """<title>校准原表</title>
        <p>HF-27 在 2025 年 7 月 3 日的风速读数为每秒 5 米。</p>""",
    }

    class LocalFiles:
        def __init__(self, audit, hosts, timeout):
            self.hosts = set(hosts)
            self.timeout = timeout
            self.policy_checks = set()
            self.content_requests = Counter()
            self.stopped = set()

        def sitemap_urls(self, site):
            self.policy_checks.add(site)
            return [root + "index.xml"]

        def get(self, url, types, size, **options):
            self.policy_checks.add(host)
            self.content_requests[host] += 1
            return files[url].encode()

    terms = ["海风观测站", "更正", "风速", "HF-27", "HF-99", "2025-07-03"]
    if rounds is not None:
        return explore(demo(), PublisherPlan([host], terms, 1, 2, rounds=rounds), session=LocalFiles)
    first = explore(demo(), PublisherPlan([host], terms, 1, 2), session=LocalFiles)
    return explore(first, PublisherPlan([host], terms, 1, 3), session=LocalFiles)


def pdf_demo():
    """Synthetic PDF transcripts. Nothing is fetched or read from disk."""
    from .headlines import from_snapshots
    from .pdfs import local_pages

    host = "https://example.org/"
    home = """
        <a href="daily.pdf">海风观测站 · 逐日观测日志</a>
        <a href="errata.pdf">海风观测站 · 仪器更正单</a>
        <a href="calibration.pdf">海风观测站 · 校准记录</a>
    """
    doc = from_snapshots(demo(), [(host, home.encode())], terms=["海风观测站"])
    days = [
        f"2025年7月{n}日　HF-27　海风观测站西侧采样点。"
        + ("风速初报 6.5 m/s，待核对。" if n == 3 else "今日观测已归档。")
        for n in range(1, 14)
    ]
    text = ("\f".join(days) + "\f").encode()
    daily = host+"daily.pdf"
    doc = local_pages(doc, text, daily, terms=["HF-27", "2025-07-03"], text=True, pages=13)
    doc = local_pages(doc, text, daily, text=True, recover=2)
    correction = "海风观测站 · 仪器核对表\f\f更正 HF-27 于 2025年7月3日的读数，风速应为 7.2 m/s。\f"
    return local_pages(doc, correction.encode(), host+"errata.pdf", text=True,
                       terms=["HF-27", "风速", "更正", "2025-07-03"])
