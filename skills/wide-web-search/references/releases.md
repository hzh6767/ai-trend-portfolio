# Wide Web Search 1.4.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0/wide-web-search-1.4.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0)

## 这次有什么变化

- **合并多轮检索**　`combine` 将多个已保存的搜索报告放在一起，按轮次列出新网址、已有网址的新内容和重复记录。相同链接的旧摘要和摘录都能继续查到。每条记录带有合并报告编号，便于导入知识库后追溯。
- **对照原始记录**　离线网页可以并排核对两条记录，标出变化字段。命中较多的网址每页展示 20 条，筛选时匹配的记录排在前面。
- **给 AI 使用**　新增第八个 MCP 工具 `search_combine`。网页、命令行和 MCP 可以按来源轮次及变化类型缩小范围。查询中多个条件必须在同一条记录上成立。
- **处理长报告**　逐条写出 HTML 和 JSON Lines，减少导出时的临时内存。修复中日文句子与网址相邻时漏掉编号、日期和量值的问题。

## 离线试用

下载单文件程序后运行下列命令。需要 Python 3.10 或更新版本。示例全部使用虚构数据。

~~~sh
python wide-web-search.pyz demo --discovery --out research/first
python wide-web-search.pyz demo --update --out research/second
python wide-web-search.pyz combine research/first research/second --out research/both --json
python wide-web-search.pyz inspect research/both --batch R2 --change new_evidence --json
python wide-web-search.pyz mentions research/both "HF-27" --also "7.2m/s" --batch R2 --json
python wide-web-search.pyz verify research/both --json
~~~

打开 `research/both/report.html`，在 R2 下点 **旧网址的新内容**，即可对照 `6.5 m/s` 和 `7.2 m/s`。两轮共有 9 条记录、6 个网址。第二轮补到一个新网址和一条旧网址的新摘要，还有一条重复记录。实际检索的差异可能来自不同的摘要、查询或日期标注，不能据此认定网页已更正。

## Upgrade notes

Combine two or more saved reports offline with `combine`. The audit and observations must match each input's manifest. Check older reports before using `rebuild` to generate their first manifest. Keep the original directories for resuming network searches. Inspect each batch separately when the date ranges differ.

Use `search_combine` with two or three distinct session IDs. In MCP, `search_evidence` now returns 10 observations by default and up to 20 per page. Pass `next_offset` as `offset` until the next value is null. A combined run counts toward the three most recent runs kept in memory.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0/wide-web-search-1.4.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.4.0/downloads/wide-web-search-v1.4.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[1.3.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.3.0) · [1.2.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.2.0) · [1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
