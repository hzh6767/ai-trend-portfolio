"""Small offline illustration. All observations and URLs are synthetic."""

from __future__ import annotations

import json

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
