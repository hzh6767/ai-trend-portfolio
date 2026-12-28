# Wide Web Search 1.7.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0/wide-web-search-1.7.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0)

## 这次有什么变化

- **补查首页和公告列表**　用 `feeds --publisher HOST --headlines` 复用首页，也可以用 `headlines` 检查指定网页或本地快照。记录链接位置、命中词和排除原因。程序不会自动打开候选文章。
- **合并统计新增网址**　区分仅订阅、仅列表页、两者共同发现以及已有网址。查看正文摘录后仍保留原发现途径。
- **核查遗漏**　优先保留不同的同主机候选网址。报告分别列出未显示的匹配位置、未收录的不同网址和原文里尚未查过的词。
- **追溯出处**　可按 `H1#10` 核对原始链接。网页没有标题时，不再把上游链接文字算作原文标题。MCP 新增 `search_headlines` 和 `search_headline_items`，离线处理传入的 HTML。

## 离线试用

下载单文件程序后运行下列命令。需要 Python 3.10 或更新版本，示例使用虚构数据。

~~~sh
python wide-web-search.pyz demo --headlines --out research/pages
python wide-web-search.pyz headline-items research/pages --status candidate --json
python wide-web-search.pyz inspect research/pages --publisher-group additional --json
python wide-web-search.pyz inspect research/pages --headline "H1#10" --json
python wide-web-search.pyz verify research/pages --json
~~~

打开 `research/pages/report.html`。展开 **发布者补查** 可以看到去重后新增的 4 个网址。切换到 **列表页链接**，查看 7 个匹配位置和相应的处理理由。请核对原文后再引用。

## Upgrade notes

Use `feeds RUN --publisher HOST --headlines --out NEW` to inspect the homepage alongside advertised feeds. Use `headlines RUN --snapshot PAGE_URL FILE --out NEW` for offline analysis. Review positions with `headline-items` and read only selected public targets with `read RUN --host HOST --headline "H1#3" --out NEW`. Substitute the actual host and candidate reference.

MCP clients can pass supplied HTML using `search_headlines` and review positions with `search_headline_items`. Link labels stay outside article mentions. Use `publisher_coverage` for net URL additions. The extracted skill includes an offline evaluation with labeled link positions.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0/wide-web-search-1.7.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.7.0/downloads/wide-web-search-v1.7.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[1.6.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.6.0) · [1.5.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.5.0) · [1.4.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.4.0) · [1.3.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.3.0) · [1.2.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.2.0) · [1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
