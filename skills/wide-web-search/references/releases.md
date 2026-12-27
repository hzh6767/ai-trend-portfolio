# Wide Web Search 1.2.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0/wide-web-search-1.2.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0)

## 这次有什么变化

- 用 `mentions` 或 MCP 的 `search_mentions` 检索已经保存的记录。可以临时添加要核对的词、数字或日期，直接查看匹配的文字和出处。指定多个条件时，它们需要出现在同一条记录里。
- 在报告里点选一个细节，查看真正命中的标题、摘要或摘录。同一网址出现多个年份时，准确命中和待复核项会分别标明。
- 检索先轮换主题、别名和来源。名称检索记录会区分没有完成的查询和完成后没有返回网址的查询。
- 阅读短标题、列表和表格行。相同关键词继续读取时，已经尝试过的页面会让出位置。超出三段摘录上限的匹配词也会留在日志中。
- `verify` 核对八个文件的字节数和 SHA-256。`rebuild` 用原始命中和检索记录离线重建报告。搜索本身的结果超过两万条后仍能打开。

## 离线试用

下载单文件程序后，在同一目录执行以下命令。需要 Python 3.10 或更新版本。示例使用虚构资料。

~~~sh
python wide-web-search.pyz --version
python wide-web-search.pyz demo --out research/demo
python wide-web-search.pyz verify research/demo --json
python wide-web-search.pyz mentions research/demo "2025-07-03" --json
~~~

最后一条命令会返回两条记录，其中一条写明年份，另一条只有月日。可加 `--dates exact` 只看含完整目标日期的字段。打开 `research/demo/report.html` 可以查看相同的来源记录。

## Upgrade notes

The CLI, agent skill and MCP server use the same Python package. The server now exposes six tools. Existing runs remain readable. A folder from an older release has no original checksum baseline. Keep the folder that contains `run.json` and `.checkpoint/` if you want to resume its network searches.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0/wide-web-search-1.2.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.2.0/downloads/wide-web-search-v1.2.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[Earlier GitHub release · 1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
