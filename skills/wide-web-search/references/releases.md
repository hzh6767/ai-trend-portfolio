# Wide Web Search 1.6.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0/wide-web-search-1.6.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0)

## 这次有什么变化

- **补查原始公告**　指定可信官网后，自动查找同主机公开的订阅入口。也可以直接提供 RSS、Atom 或 JSON Feed 文件。只处理提供的文件时无需联网。
- **查明遗漏原因**　订阅条目页逐项显示命中、未收录、推荐链接、跳转代码和缺失正文。可用 `F1#2` 精确核对同一网址上的不同版本。
- **对照新增信息**　将订阅记录与现有检索结果比较，区分新增网址、原网址上的不同记录及重复内容。离线评测可分别统计关键词匹配和实际收录。
- **MCP 接入**　新增 `search_feeds` 和 `search_feed_items`，接受调用方已有的订阅文本，不读取任意文件或外部网址。

## 离线试用

下载单文件程序后运行下列命令。需要 Python 3.10 或更新版本，示例全部使用虚构数据。

~~~sh
python wide-web-search.pyz demo --feeds --out research/feed-demo
python wide-web-search.pyz feed-items research/feed-demo --status unretained --json
python wide-web-search.pyz inspect research/feed-demo --feed "F1#2" --json
python wide-web-search.pyz mentions research/feed-demo "7.2 m/s" --feed "F1#2" --json
python wide-web-search.pyz verify research/feed-demo --json
~~~

打开 `research/feed-demo/report.html` 的 **订阅条目**。11 条记录中有 6 条命中。5 条可收录，另有 1 条缺网址，仍可在检查清单里找到。`F1#1` 与 `F1#2` 展示同址首报和更正。

## Upgrade notes

Use `feeds RUN --publisher HOST --out NEW` to check declared feeds on a trusted public host. Use `--file` alone for offline snapshots. All network access in this step is opt-in. Feed pages only describe the returned snapshot. Follow up on unretained entries, incomplete text and related links before drawing conclusions.

The MCP server now supports supplied feed text with `search_feeds` and entry-level inspection with `search_feed_items`. Save the new run ID. The extracted skill includes `scripts/evaluate_feeds.py` and sample relevance labels. Existing date, comparison and offline inspection commands remain available.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0/wide-web-search-1.6.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.6.0/downloads/wide-web-search-v1.6.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[1.5.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.5.0) · [1.4.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.4.0) · [1.3.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.3.0) · [1.2.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.2.0) · [1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
