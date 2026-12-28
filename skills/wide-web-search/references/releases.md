# Wide Web Search 1.8.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0/wide-web-search-1.8.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0)

## 这次有什么变化

- **补查站点地图**　支持指定发布者主机、公开地图网址或本地 XML、文本和 gzip 文件。按原位置保留线索，正文另行核对。
- **分批检查**　`sitemap-items --queue` 列出待查和暂缓的文件。`sitemaps --resume` 沿用原检索词继续访问选定的主机。
- **按检索词查漏**　检查每个词有多少匹配位置、多少条进入索引。网址中的任务编号保留内部连字符。用 `--matched-term` 筛选目标词。
- **查验线索**　对照订阅、列表页和站点地图，区分新增网址和重复发现。报告分开显示新闻发布时间与最后修改时间。
- **MCP 离线工具**　`search_sitemaps` 导入已取得的公开文本，`search_sitemap_items` 分页检查原始位置。两个工具均不发网络请求。

## 离线试用

下载单文件程序后运行下列命令。需要 Python 3.10 或更新版本，示例使用虚构数据。

~~~sh
python wide-web-search.pyz demo --sitemaps --out research/maps
python wide-web-search.pyz sitemap-items research/maps --matched-term 风速 --json
python wide-web-search.pyz inspect research/maps --publisher-group sitemap_only --json
python wide-web-search.pyz inspect research/maps --sitemap "M1#10" --json
python wide-web-search.pyz verify research/maps --json
~~~

打开 `research/maps/report.html` 的 **站点地图**。示例原有 2 个网址，三个渠道合并后共 9 个，3 个新增网址只在站点地图出现。请先核实文章再引用。

## Upgrade notes

Use `sitemaps RUN --host HOST --out NEW` for an approved publisher or `sitemaps RUN --snapshot URL FILE --out NEW` to inspect a local file. Review `sitemap-items NEW --queue` for pending files and `sitemap-items NEW --status pending` for unread articles. Use the exact recorded position and selected host with `read` to check public articles.

Only leads are added from sitemaps. Each file records caps, exclusions and term retention. The offline report groups URL additions across three channels. In MCP, supply public XML or text with `search_sitemaps` and page through `search_sitemap_items`. The extracted ZIP includes a position evaluator and fixed labels. No public publisher snapshots or private research reports are included.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0/wide-web-search-1.8.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.8.0/downloads/wide-web-search-v1.8.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[1.6.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.6.0) · [1.5.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.5.0) · [1.4.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.4.0) · [1.3.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.3.0) · [1.2.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.2.0) · [1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
