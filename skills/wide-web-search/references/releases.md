# Wide Web Search 1.3.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0/wide-web-search-1.3.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0)

## 这次有什么变化

- 根据首轮公开结果自动追查编号、日期和量值。手工指定的未命中细节、网站和时间要求优先。没有合适的新词时，剩余额度继续用在原查询上。
- 离线报告中的 **发现的线索** 可以按来源、类型和进度筛选。选一条线索即可查看对应记录、原始文字和追查日志。相同网址只统计一次。
- 在命令行用 `leads`，在 MCP 客户端用 `search_leads`。两种入口都可以追到原始观察记录，查看查询进度和新增匹配网址数。
- 支持中、英、日、法、德、西六种日期写法，以及明确的不同地区小数格式和常见排版连字符。数值保留正负号、百分号和小数精度。

## 离线试用

下载单文件程序后，在同一目录执行下列命令。需要 Python 3.10 或更新版本。示例使用虚构数据，全部在本地运行。

~~~sh
python wide-web-search.pyz --version
python wide-web-search.pyz demo --discovery --out research/station
python wide-web-search.pyz verify research/station --json
python wide-web-search.pyz leads research/station --json
python wide-web-search.pyz mentions research/station "6.5m/s" --json
~~~

打开 `research/station/report.html`，核对编号 `HF-27` 和两种风速写法。示例有意只给三次请求额度，留下一个尚未完成的日期查询和一个未列入计划的编号。这个示例用于演示统计方法，不能推算真实网络的检索覆盖率。

## Upgrade notes

The CLI, agent skill and seven MCP tools share a Python package. Existing 1.2 reports can be inspected and rebuilt offline. Resuming an expanded deep or exhaustive search can send newly observed public terms to your selected providers within the remaining request budget. Use `--no-expand` when starting a new search to disable automatic follow-up requests. In MCP use `"expand": false`. Original URL access still requires an explicit reading step.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0/wide-web-search-1.3.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.3.0/downloads/wide-web-search-v1.3.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[Version 1.2.0](https://github.com/hzh6767/ai-trend-portfolio/blob/6f1337444901a55d5506a335694079b92e3ddb13/skills/wide-web-search/references/releases.md) · [Earlier GitHub release · 1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
