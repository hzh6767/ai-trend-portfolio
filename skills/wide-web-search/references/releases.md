# Wide Web Search 1.5.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0/wide-web-search-1.5.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0)

## 这次有什么变化

- **按日期补查**　Crossref、OpenAlex、DataCite、Open Library、arXiv、Internet Archive、Hacker News 和 Stack Overflow 支持按各自的日期字段检索。保留普通检索计划，在同一预算内尝试多个时段。
- **找出日期缺口**　命令行、网页和 MCP 都能查看哪些时段没有成功响应、哪些触及分页上限。提交、提问、目录日期与发表日期分别核对。
- **保留旧网址上的新线索**　同一网页可能有多个标题、日期或摘要。可以直接比较日期查询与其他检索得到的两条记录。不同字段还需回到来源核实。
- **长报告与续搜**　减少大批任务重复检查的次数，加快未完成任务筛选。DataCite 响应过大时，可在重试额度内改取标题、年份和发布者。缺少摘要的记录会有标记。

## 离线试用

下载单文件程序后运行下列命令。需要 Python 3.10 或更新版本，示例全部使用虚构数据。

~~~sh
python wide-web-search.pyz demo --calendar --out research/calendar
python wide-web-search.pyz windows research/calendar --json
python wide-web-search.pyz inspect research/calendar --window D3 --publication inside --window-only --json
python wide-web-search.pyz mentions research/calendar "HF-27" --window-change new_evidence --json
python wide-web-search.pyz verify research/calendar --json
~~~

打开 `research/calendar/report.html` 的 **日期检索**。共 6 个时段、8 条记录、5 个网址。D3 找到了 2 月 29 日更正的读数 `7.2 m/s`。D6 在旧网址发现了不同的标题。D5 返回的日期超出请求范围，仍可检查原始记录。

## Upgrade notes

Supply `--since` or `--until` to add provider date filters. The default `auto` mode reuses ordinary requests when resuming earlier searches. Use `--date-windows off` in a new run to disable native date probes. Calendar units require both dates. All requests share one budget. For a fresh look at a period use a new output directory.

Page through `windows` or use the existing MCP tool `search_audit` with `section` set to `windows`. Inspect both `new_url` and `new_evidence` with `window_change`. A submission or catalog date does not establish a publication date. The extracted skill includes `scripts/evaluate_dates.py` for comparing saved results offline.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0/wide-web-search-1.5.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.5.0/downloads/wide-web-search-v1.5.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[1.4.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.4.0) · [1.3.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.3.0) · [1.2.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.2.0) · [1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
