# Wide Web Search 1.10.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.10.0/downloads/wide-web-search-v1.10.0/wide-web-search-1.10.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.10.0/downloads/wide-web-search-v1.10.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.10.0/downloads/wide-web-search-v1.10.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.10.0/downloads/wide-web-search-v1.10.0)

## 按页核对 PDF

- 在已有检索记录中整理附件链接和出处。`plan` 可预览 PDF 队列，`explore` 可按指定主机和限额继续读取。
- 在同一文件里追踪关键词出现在第几页、第几处。`pdf-items --needs-context` 会列出未摘录和靠近摘录边缘的命中。`pdfs --recover 8` 可补查上下文。
- 中英文报告区分文件换版、未读页、无文字页、截短页和未核对的摘录。合并结果后仍可返回原始检查记录。
- 改善全文、订阅和列表里的 Unicode 字符定位。新增两个只处理内存数据的 MCP 工具，以及[可复现的标注评分和多语言测试](pdf-evaluation.md)。

## Try the standalone program offline

~~~sh
python wide-web-search.pyz demo --pdfs --out research/pdf
python wide-web-search.pyz pdf-items research/pdf --needs-context --json
python wide-web-search.pyz verify research/pdf --json
~~~

Open `research/pdf/report.html` and select **PDFs**. Compare the daily log with the correction. Pages 11–13 still need excerpts. The [complete offline exercise](pdf-evaluation.md) uses the ZIP's transcript and label file to recover and score them.

Use Python 3.10 or later. Supplied page text needs only the standard library. Binary PDFs require up-to-date Poppler tools on PATH. Automated PDF downloads remain off by default. The MCP server accepts inline text and never runs a converter. Check original documents for OCR errors, multi-column text, revised figures and page numbering. A completed page queue cannot establish that all relevant sources were found.

To rebuild both downloads from the extracted skill, run `python scripts/check.py` and `python scripts/package.py --stored`. Compare the resulting hashes with the linked checksums. The command-line application includes the runtime. The full ZIP also includes the skill, test data, evaluation scripts and documentation.

---

## Previous release · 1.9.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0/wide-web-search-1.9.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0)

### 这次有什么变化

- **自动补查**　`explore` 在检索后检查指定网站的订阅、首页、站点地图和公开文章。`--publisher` 选择精确主机，`--term` 可以单独指定补查词。
- **按需续查**　`plan --from` 可以离线查看剩余工作和优先读取的文章。`explore --from` 沿用已核对的报告，跳过相同用词下已检查的队列项，保留站点停止状态。
- **核对原文**　在报告里区分线索、正文命中和保留的摘录。“全部轮次汇总”按页面去重，点击一个词的首条摘录可直达原句和位置。合并报告会更新摘录编号。
- **识别订阅格式问题**　遇到相邻的 XML 命名空间声明缺少空格时，程序尝试补空格后重新解析，保留原始字节的校验值，并在报告中标明处理结果。

### 离线试用

下载单文件程序后运行下列命令。需要 Python 3.10 或更新版本。示例只用内置虚构数据。

~~~sh
python wide-web-search.pyz demo --explore --out research/example
python wide-web-search.pyz plan --from research/example --publisher example.org --json
python wide-web-search.pyz mentions research/example HF-27 --scope quote --json
python wide-web-search.pyz verify research/example --json
~~~

打开 `research/example/report.html`，选择“自动补查”下的“全部轮次汇总”。两轮共找到 6 个网址，4 页有摘录。`HF-27` 出现在两轮的正文中，`HF-99` 只在链接中出现。

### Upgrade notes

Use `explore TOPIC --publisher HOST --out RUN` to search providers and inspect selected public publishers. Preview known publisher work offline with `plan --from RUN --publisher HOST`. Continue with `explore --from RUN --publisher HOST --out NEXT`. Each pass requires exact hostnames. Provider retries use `search --resume RUN/providers` separately. The CLI keeps the publisher budget separate from the search budget. A regular `search` and the MCP server retain their existing network scope.

Each pass records unopened leads, text matches, exact excerpt references and pending work. The offline report opens the original passage and can return to the same filters. All-pass counts deduplicate request paths and retain earlier evidence when a later pass has no matches. An empty queue describes only known paths.

Download the [ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0/wide-web-search-1.9.0.zip) for a complete agent skill, including the scripts, source, tests and references. The [single-file program](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0/wide-web-search.pyz) supports the same CLI commands and MCP server. Check the downloaded bytes against the [checksum list](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.9.0/downloads/wide-web-search-v1.9.0/SHA256SUMS.txt) before use.

To reproduce the distribution, extract the ZIP and run these commands from the `wide-web-search` directory.

~~~sh
python scripts/check.py
python scripts/package.py --stored
~~~

The distribution format fixes file order, timestamps, permissions and line endings. Stored ZIP entries avoid differences across compression library versions. A normal local build without `--stored` makes smaller, compressed archives. Only the stored build matches the published checksums.

Public searches still depend on the selected indexes, access conditions, language and request budget. A local integrity check cannot measure web coverage or verify a publisher's claims.

[1.8.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.8.0) · [1.7.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.7.0) · [1.6.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.6.0) · [1.5.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.5.0) · [1.4.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.4.0) · [1.3.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.3.0) · [1.2.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.2.0) · [1.1.0](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.1.0)
