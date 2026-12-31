# Wide Web Search 1.17.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/wide-web-search-1.17.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0)

## 补充原始出处，减少长尾结果中的同名干扰

- 新增 `wiki-citations`，从单个百科词条的具名参考资料中寻找主题线索，保留词条版本和外部网址。使用前需核对原文。
- 结合目录描述和其他来源的标题，为有歧义的英文译名补充限定词。优先检索能返回多家相关网站的来源，继续遵守用户的来源选择和请求预算。
- 报告中的“仅作线索”保留证据不足的结果。也可使用 `inspect RUN --focus lead_only --json` 或 MCP 的 `search_page`。推荐视图收起弱相关和仅作线索的结果，全部视图保留它们。

## Offline example

Use Python 3.10 or newer. The demo creates fictional data. Preview reuse without contacting providers, then check the report files.

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo --json
python wide-web-search.pyz inspect research/round-demo --distinct --json
python wide-web-search.pyz update research/round-demo --dry-run --json
python wide-web-search.pyz verify research/round-demo --json
~~~

---

## Previous release · 1.16.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.16.0/downloads/wide-web-search-v1.16.0/wide-web-search-1.16.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.16.0/downloads/wide-web-search-v1.16.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.16.0/downloads/wide-web-search-v1.16.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.16.0/downloads/wide-web-search-v1.16.0)

## 中文长尾与弱相关复核

- 中文普通短词优先查新闻标题，空页时在预算内尝试完整短语。补充简繁体检索、论文摘要和档案主题，减少把附带提及排在前面。
- 对目录同名、自动译名歧义、栏目页和聚合简报降低权重，保留原始网址和用户提供的别名。
- 复查有标题证据的弱相关记录，符合条件时提升到延伸组。点报告中的“从弱相关找回”，或使用 `inspect RUN --focus recovered --json` 和 MCP `search_page` 的 `recovered` 筛选。仍需人工确认名称与原文。

## Offline example

Use Python 3.10 or newer. The demo creates fictional data. Preview reuse without contacting providers, then check the report files.

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo --json
python wide-web-search.pyz inspect research/round-demo --distinct --json
python wide-web-search.pyz update research/round-demo --dry-run --json
python wide-web-search.pyz verify research/round-demo --json
~~~

---

## Previous release · 1.15.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.15.0/downloads/wide-web-search-v1.15.0/wide-web-search-1.15.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.15.0/downloads/wide-web-search-v1.15.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.15.0/downloads/wide-web-search-v1.15.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.15.0/downloads/wide-web-search-v1.15.0)

## 单轮排序、来源和速度

- 结合正文线索、同名目录条目、标题内容和账户页面特征排序，保留原始记录及分值。疑似标签目录、站内搜索和编辑入口降低排名，不用于推断主题。
- 新增 Mwmbl 网页索引与 Europe PMC 论文标题检索。译名补查优先跨类别和新主机，减少重复新闻查询。
- 普通主题在 Internet Archive 按标题或主题检索。Google 新闻对简短的多词名称使用短语查询。需要仅在正文出现的线索时建议用其他来源交叉检索。
- 最多 8 个不同服务并发，提前启动不依赖其他返回值的任务。原请求预算、重试、暂停与单服务间隔继续生效。

## Offline example

Use Python 3.10 or newer. The demo creates fictional data. Preview reuse without contacting providers, then check the report files.

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo --json
python wide-web-search.pyz inspect research/round-demo --distinct --json
python wide-web-search.pyz update research/round-demo --dry-run --json
python wide-web-search.pyz verify research/round-demo --json
~~~

---

## Previous release · 1.14.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.14.0/downloads/wide-web-search-v1.14.0/wide-web-search-1.14.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.14.0/downloads/wide-web-search-v1.14.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.14.0/downloads/wide-web-search-v1.14.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.14.0/downloads/wide-web-search-v1.14.0)

## 多轮搜索与证据核对

- `update` 融合多份已验证的历史报告，复用成功查询和空页。先用 `--dry-run` 看计划，需要重查旧内容时加 `--refresh`。
- 首轮结果决定后续请求分配。可跟进一层有出处的子主题，失败后尝试其他已选的可用来源。请求上限仍然有效。
- `inspect --distinct` 和 HTML 报告能折叠疑似转载，交叉核查列出需要比较的数字、日期与措辞。请回到原文确认上下文和独立性。
- 默认使用本地词汇信号。可选 `--encoder` 启用 384 维多语言 MiniLM。模型文件和推理依赖需单独安装。旧版报告可以离线重排。

## Offline example

Use Python 3.10 or newer. The demo creates fictional data. Preview reuse without contacting providers, then check the report files.

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo --json
python wide-web-search.pyz inspect research/round-demo --distinct --json
python wide-web-search.pyz update research/round-demo --dry-run --json
python wide-web-search.pyz verify research/round-demo --json
~~~

---

## Previous release · 1.13.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.13.0/downloads/wide-web-search-v1.13.0/wide-web-search-1.13.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.13.0/downloads/wide-web-search-v1.13.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.13.0/downloads/wide-web-search-v1.13.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.13.0/downloads/wide-web-search-v1.13.0)

## 识别同名含义，按语境排序

- 搜索「苹果」可以分开查看公司和水果。中英文分类器在本地运行，结合查询意图和本轮词汇调整排序。HTML 报告默认收起弱相关网址，选择「全部」即可恢复。命令行和 MCP 仍可翻阅每条原始记录。
- 中文优先的深度模式新增维基词典、维基语录和電腦王阿達。穷尽模式还增加维基教科书和维基文库。指定来源时沿用你的选择。
- 首轮缺少站点、语言或新闻线索等情况可触发自动补搜。深度模式最多两项，穷尽模式最多四项，使用原请求额度。审计记录列出触发原因、请求状态和去重后的新增网址。

## Try it offline

Use Python 3.10 or newer. The demo uses fictional data. Open the HTML report to switch between relevance levels, or page through all URLs using `inspect`. Relevance and meaning are estimates. Check original sources before citing a result.

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo --json
python wide-web-search.pyz inspect research/round-demo --focus recommended --json
python wide-web-search.pyz verify research/round-demo --json
~~~

---

## Previous release · 1.12.1

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.12.1/downloads/wide-web-search-v1.12.1/wide-web-search-1.12.1.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.12.1/downloads/wide-web-search-v1.12.1/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.12.1/downloads/wide-web-search-v1.12.1/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.12.1/downloads/wide-web-search-v1.12.1)

## 找回短页后面的结果和被跳过的文章

- SearXNG 单页返回较少时，程序会在原定页数和请求限额内继续查找。旧版保存的非空短页也能直接续查。每个检索词按实际保留的记录排序。
- 维基百科、维基新闻、维基数据和维基百科外链会跳过损坏的单条记录，保留同页其他结果。维基百科和维基新闻按服务指定的位置翻页。旧断点若提示 `estimated_offset`，请在新目录重查以取得准确位置。
- 站点地图保留发布方原始路径编码，例如 `%2F` 和 `%23`。另一家网站提供的跨站地图链接不会再误排除当前站点的文章。旧报告已丢失的地图地址需要重新发现。站点访问规则、主机范围和请求上限继续生效。

## Verification

Six offline fixtures cover short pages, mixed valid and malformed Wiki records, and encoded sitemap paths. The SearXNG fixture returned three records on each of the first two pages. Version 1.12.0 stopped after three records. This version kept all six and stopped at the empty third page. These controlled examples measure specific failure cases. Live coverage still depends on the providers.

A separate live check for “Mars rover” retrieved 24 distinct URLs in eight successful requests across four Wiki sources. All four indicated more results. To try the offline demo with Python 3.10 or newer, download the standalone file and run the following commands in a fresh directory.

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo --json
python wide-web-search.pyz verify research/round-demo --json
~~~

---

## Previous release · 1.12.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.12.0/downloads/wide-web-search-v1.12.0/wide-web-search-1.12.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.12.0/downloads/wide-web-search-v1.12.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.12.0/downloads/wide-web-search-v1.12.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.12.0/downloads/wide-web-search-v1.12.0)

## 自动连续补查官网

- 先用 `plan` 看请求上限。给 `explore` 指定可信的 `--publisher` 和 `--publisher-rounds 3`，会按原主机继续查订阅、站点地图、文章及明确启用的 PDF。检索服务只运行一次。默认一轮，最多八轮。各轮沿用访问间隔和站点停止状态。
- 每次继续前保留一份可复核的中间报告。若任务中断，核对 `rounds/01`、`rounds/02` 等目录并选取最后完成的一轮，使用 `explore --from` 在新目录中继续。主机与限额需要重新指定。
- 在“自动补查”核对网页和 PDF 中的关键词。可跳到具体摘录和页码，多次识别同一页只计一页。PDF 下载与本机 OCR 都需要主动开启。

### 离线试用

下载单文件程序，使用 Python 3.10 或更新版本运行。演示用的是虚构站点。打开 `research/round-demo/report.html`，选择“全部轮次汇总”。程序在第三轮用完了已知队列。五篇候选文章中有四篇留下了摘录。

~~~sh
python wide-web-search.pyz demo --publisher-rounds 5 --out research/round-demo
python wide-web-search.pyz verify research/round-demo
~~~

### What a round can add

A field check started from saved search results about the Perseverance rover. With two sitemap files and two article reads per round on `science.nasa.gov`, three passes added 0, 26 and 30 new URLs. The first pass found further maps. A second run with new map reads disabled finished the remaining 52 article paths. In total, 56 pages supplied 161 short excerpts. Five pages contained “Mars Sample Return”. The Chinese term “毅力号” had no direct article quote. The report still listed 73 unchecked sitemap files.

This is one bounded example. A cleared queue cannot establish complete coverage of a website or the web. Check access stops and original documents. Machine readings can disagree or make the same error.

---

## Previous release · 1.11.0

[Skill ZIP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0/wide-web-search-1.11.0.zip) · [Python CLI / MCP](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0/wide-web-search.pyz) · [SHA-256](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0/SHA256SUMS.txt) · [GitHub files](https://github.com/hzh6767/ai-trend-portfolio/tree/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0)

## 检索扫描件，核对数字和更正

[离线对照页](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0/examples/OCR-Review-Demo.html) · [原始示例 PDF](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0/examples/OCR-Observations.pdf) · [示例校验值](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.11.0/downloads/wide-web-search-v1.11.0/examples/SHA256SUMS.txt)

下载 HTML 后用浏览器打开。示例是虚构的观测记录。第 2 页记录了 21.75 mm，第 3 页把它更正为 19.50 mm。普通提取只读到第 3 页页眉。你可以直接对照两页原图和机器摘录。

- `pdfs --ocr chi_sim+eng` 补查缺少文字的页面。`--ocr-all chi_sim+eng` 同时核对整页图像和可复制文字。每次每份文件最多检查 8 页，保留原网址、物理页码和文件校验值。
- `plan` 和 `explore` 支持 `--pdf-files 1 --pdf-ocr-all chi_sim+eng`。仅访问指定站点，在本机识别，不上传图像。缺省不开启附件下载或 OCR。
- 在报告里筛选有数字差异的页面。用 `mentions RUN 关键词 --ocr exclude` 查找其他证据。两种识别尺寸仍可能同时读错小数点，请核对原件。

## Try it offline

The full Skill ZIP includes a four-page example generator. Install current Poppler utilities, Tesseract 5 and English model data to reproduce it. The web comparison above works without installing these tools.

~~~sh
python scripts/try_ocr.py --out research/scan
python scripts/search.py pdf-items research/scan/with-ocr --has-ocr --json
python scripts/search.py mentions research/scan/with-ocr "19.50 mm" --ocr only --json
~~~

Open `research/scan/review.html`. The reference run retained three of nine expected details before OCR and all nine afterwards. A separate test on 80 synthetic pages still missed some terms. See the [reproduction steps, error counts and limitations](ocr.md).

The standalone Python program supports both OCR modes. The stdio MCP server accepts inline text and never opens local PDFs or runs the converters. Keep the source page with every citation. Web coverage and recognition accuracy are both incomplete.

---

## 上一版的 PDF 核对流程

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
