# Wide Web Search

[English](README.en.md) · [安装包和校验值](references/releases.md) · [给 AI 的 Skill](SKILL.md) · [接入 MCP](references/integration.md) · [数据格式](references/formats.md)

一套为 AI 做公开资料检索的工具。输入主题后，它会分批搜索网页、新闻、论文、档案、书籍、开源项目和社区讨论，保留每次命中的出处，并把**还有哪些地方没查到**列出来。Python 3.10 及以上即可运行。直接读取 PDF 文件时还需要 Poppler，导入分页文字可只用标准库。

## 三分钟上手

下载 [wide-web-search-1.17.0.zip](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/wide-web-search-1.17.0.zip)，解压后进入 `wide-web-search`。也可以直接进入本仓库的 `skills/wide-web-search`。

~~~sh
python scripts/search.py demo --out research/demo
python scripts/search.py search "月球探测" --alias "lunar exploration" --site nasa.gov --out research/moon
~~~

第一条命令用虚构数据生成离线示例。第二条会把公开检索词发给所选服务。打开输出目录里的 **report.html**，可以筛选来源、展开原始摘要、查找弱相关线索，或者切换到“搜索记录”看哪些查询失败了。报告自带中英文界面，可以离线打开。

也可以直接使用 [单文件程序 wide-web-search.pyz](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/wide-web-search.pyz)。下载后建议核对 [SHA-256 校验值](https://raw.githubusercontent.com/hzh6767/ai-trend-portfolio/refs/heads/releases/wide-web-search-v1.17.0/downloads/wide-web-search-v1.17.0/SHA256SUMS.txt)。

~~~sh
python wide-web-search.pyz search "詹姆斯·韦伯太空望远镜" --alias "James Webb Space Telescope" --mode exhaustive --out research/webb
~~~

在 Linux 或 macOS 上，按实际环境把 `python` 换成 `python3`。Windows 也可以用 `py -3`。

## 给 AI 使用

- **Skill**　把整个 `wide-web-search` 目录放进宿主支持的技能目录。Codex 可使用项目的 `.agents/skills/wide-web-search/`。目录内应能直接看到 `SKILL.md` 和 `scripts/`。
- **MCP**　执行 `python scripts/search.py mcp` 启动本地标准输入输出服务。支持规划、检索、合并多轮结果、逐条核对和查看缺口。[客户端配置示例](references/integration.md)
- **无脚本环境**　AI 也可以按 [SKILL.md](SKILL.md) 的分步方法使用宿主自带搜索工具，再将结果导入本工具。

可以向 AI 这样提问。

> 用 $wide-web-search 查 2024 年月球计时标准的进展。先查 NASA 原始公告，再查独立报道和更正。区分原文发布时间与其他网站转载的时间。列出仍有分歧的细节并附链接。

## 搜索后自动补查原文

`explore` 先查检索服务，接着检查指定网站的订阅源、首页链接和站点地图，再读选中的公开文章。适合已经知道哪些官网值得核对的主题。`--site` 调整搜索偏好，`--publisher` 允许程序访问你指定的精确主机。普通 `search` 保持原来的访问范围。

先运行第一行离线体验。虚构的海风观测站分两轮查到 6 个网址，4 页有原文摘录。打开 `research/example/report.html`，展开“自动补查”，选择“全部轮次汇总”。`HF-27` 在第一轮打开原文后才出现。`HF-99` 在首页链接上出现，正文中没有找到。

~~~sh
python scripts/search.py demo --explore --out research/example
python scripts/search.py plan "Perseverance rover" --alias "毅力号" --publisher science.nasa.gov --term Perseverance --term "Mars Sample Return" --term "毅力号" --budget 12 --map-files 3 --read-pages 2 --json
python scripts/search.py explore "Perseverance rover" --alias "毅力号" --publisher science.nasa.gov --term Perseverance --term "Mars Sample Return" --term "毅力号" --budget 12 --map-files 3 --read-pages 2 --out research/mars --json
python scripts/search.py plan --from research/mars --publisher science.nasa.gov --map-files 0 --read-pages 3 --json
python scripts/search.py explore --from research/mars --publisher science.nasa.gov --map-files 0 --read-pages 3 --out research/mars-next --json
~~~

两条 `plan` 命令都不联网。两条 `explore` 会联网。第一轮最多发出 12 次检索请求，另有至多 9 次指定站点请求。`--term` 只替换发布者补查用词。第二轮从保存的报告继续，跳过站点地图，最多再读 3 页。新线索或访问限制可能改变预览顺序。

- 看 `exploration.by_host` 的 `next_step`。`continue` 表示现有上限下仍有工作，`stage_disabled` 表示待查环节的限额为零。遇到 `stopped` 时停止该站访问。`queue_empty` 只表示已知路径已查完。
- 用 `exploration.term_checks` 分清链接线索、正文命中和已保留的摘录。跨轮汇总在 `exploration_coverage`。点击摘录即可查看原句和位置，再返回当前词。
- 每轮都要指定主机，输出写入新目录。首次检索的独立报告保存在 `research/mars/providers`。查漏时先看[续查与记录口径](references/formats.md#自动补查与续查)，另行检查失败、被截断和未收录的内容。

### 让剩余队列自动往下查

指定 `--publisher-rounds 3` 后，程序会在同一批官网上接着查，最多三轮。发现一轮没有新网址也可以继续，例如第一轮只拿到了下一层站点地图。默认只查一轮，范围为 1 至 8 轮。先用下面第一条命令离线试用。演示使用虚构内容，最多五轮，第三轮就会清空已知队列。

~~~sh
python scripts/search.py demo --publisher-rounds 5 --out research/round-demo
python scripts/search.py plan "Perseverance rover" --publisher science.nasa.gov --publisher-rounds 3 --term Perseverance --map-files 2 --read-pages 2 --budget 12 --json
python scripts/search.py explore "Perseverance rover" --publisher science.nasa.gov --publisher-rounds 3 --term Perseverance --map-files 2 --read-pages 2 --budget 12 --out research/rover --verbose
~~~

- 第三条命令会联网。服务检索只执行一次，上限 12 次请求。官网补查另计，三轮合计最多 22 次请求。文件数和页数是**每轮**限额。实际访问会遵守站点规则和请求间隔。遇到限流会停止访问该站，仍可继续其他已指定的站点。
- 需要再查一轮时，会先把当前完整报告写到 `research/rover/rounds/01`、`02` 等独立目录。中断后选择最近一份通过 `verify` 的报告，给 `explore --from` 传入该目录，再次指定主机、各项限额和新输出目录。正常结束时直接看 `research/rover/report.html`。
- 在“自动补查”选择单轮，查看当轮的网页和 PDF 摘录。选择“全部轮次汇总”核对首次找到原句的轮次。完全相同的 PDF 按文件校验值和页码去重，同页的多次 OCR 不会抬高页数。文件可能有未读页，OCR 也可能漏掉小数点。

## 从 PDF 追到具体页码和原句

公告里有附件时，先看 `pdf-items`。它会把检索结果、官网列表、站点地图和已读取文章里的 PDF 链接汇总到一起。一个文件可以有多个出处。程序会分开记录发现链接、检查页数、实际命中和保留摘录。

在解压后的 Skill 目录中运行下面四行。它们只使用虚构的本地材料。

~~~sh
python scripts/search.py demo --pdfs --out research/pdf
python scripts/search.py pdf-items research/pdf --needs-context --matched-term HF-27 --json
python scripts/search.py pdfs research/pdf --url https://example.org/daily.pdf --text examples/pdf-daily.txt --recover 8 --out research/pdf-next
python scripts/evaluate_pdfs.py research/pdf-next --labels examples/pdf-labels.json --json
~~~

打开 `research/pdf/report.html` 的「PDF 文档」。第一份日志已查 13 页，关键词和日期共命中 14 处，其中 3 处未摘录。第二份更正单的第 2 页没有文字，第 3 页把风速改为 7.2 m/s。第三份仅有链接。补查后，两个文件的 18 处标注上下文都进入摘录。空白页和第三份文件仍需另查。

- **自动读附件**　在 `plan` 和 `explore` 命令中加入 `--pdf-files 2 --pdf-pages 12`。每轮最多下载 2 份，每份检查 12 页，范围限于已指定的精确主机。缺省不下载 PDF。用 `plan --from` 离线预览后续文件和页码。
- **指定文件**　用 `pdfs RUN --url URL --file FILE --term 关键词 --out NEW` 检查本地文件。在线读取时，将 `--file FILE` 换成 `--publisher HOST`。原始地址需要是无查询参数的公开 HTTPS PDF 链接。二进制文件需要在系统路径中找到 `pdfinfo` 和 `pdftotext`。
- **续查与核对**　重复同一输入和检索词可接着查未读页面。加 `--recover 8` 可补查最多 8 条未摘录或靠近摘录边缘的命中。用 `--term HF-27 --first-page 3 --occurrence 2` 单独核对第 3 页第 2 次出现的位置。页码按文件顺序计算。扫描件、分栏或表格要对照原页。

[数据格式及上限](references/formats.md#pdf-文档) · [MCP 接入](references/integration.md#check-supplied-pdf-text) · [复现实验和自行标注](references/pdf-evaluation.md)

## 检索扫描件和图片里的更正

下载完整 Skill 后，安装带 `pdftoppm` 的 Poppler、Tesseract 5 和所需的语言包。下面的示例只需要英文模型，所有页面都在本机生成。

~~~sh
python scripts/try_ocr.py --out research/scan
~~~

打开 `research/scan/review.html`。第 2 页是图像，第 3 页有可复制的页眉，图片正文更正了第 2 页的数据。切换页面可以对照原图、普通提取和机器识别结果。第 4 页特意留白。脚本会把实际得分和漏掉的项目写进 `score.json`。

- **原页没有文字**　给 `pdfs` 加 `--ocr chi_sim+eng`。它会优先补查同一文件和查词组合中没有文字的页面，也会在后续未读页上使用 OCR。
- **页眉可复制，正文是扫描件**　改用 `--ocr-all chi_sim+eng`。它会单独检索原文字层和整张页面，保留各自的出处。每次最多检查 8 个物理页。识别在本机完成，程序不会下载模型。
- **自动查附件**　在 `plan` 和 `explore` 中使用 `--publisher HOST --pdf-files 1 --pdf-ocr-all chi_sim+eng`。只想补无文字页时用 `--pdf-ocr`。在线读取沿用指定主机、访问规则和请求上限。
- **避免把 OCR 当成已核实事实**　在「PDF 文档」筛选“数字有分歧”的页面。对同一个词分别运行 `mentions RUN 关键词 --ocr only` 和 `mentions RUN 关键词 --ocr exclude`，看哪些证据完全依赖机器识别。两次识别也可能同时漏掉小数点。

[可复现示例、识别条件与局限](references/ocr.md) · [文件和检查记录](references/formats.md#pdf-文档)

## 从站点地图补查旧文章

搜索引擎、订阅源和官网首页覆盖的时间范围各不相同。站点地图能补充已经从首页撤下的链接，尤其适合用专有名词、任务编号或旧标题查找历史公告。

先用虚构数据试一下，全程离线。

~~~sh
python scripts/search.py demo --sitemaps --out research/maps
python scripts/search.py inspect research/maps --publisher-group sitemap_only
python scripts/search.py sitemap-items research/maps --matched-term 风速
python scripts/search.py inspect research/maps --sitemap "M1#10" --json
python scripts/evaluate_sitemaps.py research/maps --labels examples/sitemap-labels.json
~~~

示例从 2 个网址开始，订阅、列表页和站点地图合并后共有 9 个。3 个新增网址只在站点地图里出现。打开 `research/maps/report.html` 的 **站点地图**，查看文件、原始位置、未收录原因和每个词的保留数。`M1#1` 和 `M1#10` 表示不同的原始位置。

在已有报告上，把 `ORIGINAL` 换成实际目录。下面第一条命令会联网，只联系明确选择的主机。它先检查 `robots.txt`，按文件上限读取该主机声明的地图。后面两条命令离线检查待查文件和文章线索。

~~~sh
python scripts/search.py sitemaps ORIGINAL --host science.nasa.gov --term "lunar eclipse" --term eclipse --max-files 2 --out research/nasa-maps
python scripts/search.py sitemap-items research/nasa-maps --queue --json
python scripts/search.py sitemap-items research/nasa-maps --matched-term "lunar eclipse" --json
~~~

如果还有待查文件，可用 `sitemaps research/nasa-maps --host science.nasa.gov --resume --out research/nasa-more` 再处理一批。`--snapshot 地图网址 本地文件` 支持 XML、文本和 gzip，离线索引中的子文件需要单独提供。用 `read` 打开可信文章前，先核对目标主机、编号和访问规则。网址和标题只提供线索，`lastmod` 只表示修改时间。

[文件限制、逐词计数与续查](references/formats.md#核对站点地图) · [评测脚本及 NASA 样本的范围](references/sitemap-evaluation.md)

## 从官网列表页找订阅漏掉的链接

有些公告只在首页或新闻列表出现。加上 `--headlines`，程序会复用订阅检查时已取得的首页。也可以直接选定可信的 HTTPS 列表页。此步骤只读指定的页面，候选链接要另行选择才会打开。

下列命令使用虚构数据，运行时无需联网。

~~~sh
python scripts/search.py demo --headlines --out research/pages
python scripts/search.py inspect research/pages --publisher-group additional
python scripts/search.py headline-items research/pages --status pending
python scripts/search.py inspect research/pages --headline "H1#10" --json
python scripts/evaluate_headlines.py research/pages --labels examples/headline-labels.json
~~~

示例中原有 2 个网址，合并后有 6 个。新增的 4 个网址中，有 2 个只来自订阅，1 个只来自列表页，1 个两边都有。打开 `report.html`，展开 **发布者补查** 筛选这几组结果。在 **列表页链接** 搜索 `H1#10`，能看到这条线索来自一张图片的文字说明。

在实际检索目录上运行以下命令会联网。把 `ORIGINAL` 换成已有报告的路径。

~~~sh
python scripts/search.py feeds ORIGINAL --publisher www.nasa.gov --headlines --term Moon --term lunar --out research/nasa
python scripts/search.py headline-items research/nasa --status candidate --json
~~~

在一次月球探测样本中，订阅和首页共把 710 个网址补到 713 个。2 个新网址在两边都出现，1 个只在首页出现。这个数字只适用于当次样本。[核对原文、离线快照与限制](references/formats.md#核对列表页链接) · [评测方法与已知误匹配](references/headline-evaluation.md)

## 从发布者订阅源补查公告

想找刚发布的公告或同一网址上的更正时，可以在已有报告上补查 RSS、Atom 和 JSON Feed。下列示例完全离线，包含两份虚构订阅、同址更正和一条缺少网址的记录。

~~~sh
python scripts/search.py demo --feeds --out research/feed-demo
python scripts/search.py feed-items research/feed-demo --status unretained
python scripts/search.py inspect research/feed-demo --feed "F1#2"
python scripts/evaluate_feeds.py research/feed-demo --labels examples/feed-labels.json
~~~

打开 `research/feed-demo/report.html` 的 **订阅条目**。`F1#1` 和 `F1#2` 分别是首报和更正。`F1#3` 的关键词只出现在推荐区。`F1#4` 没有可用网址，仍会出现在检查清单中。

有真实检索目录后，把下方的 `ORIGINAL` 换成该目录。程序先读取所选官网首页，按每站最多两个入口检查同一主机公开列出的订阅源。只联系指定主机，不访问条目链接。该步骤需要联网。

~~~sh
python scripts/search.py feeds ORIGINAL --publisher www.nasa.gov --publisher global.jaxa.jp --term 月球 --term Moon --term lunar --out research/news --json
python scripts/search.py inspect research/news --feed-change new_url
python scripts/search.py inspect research/news --feed-change new_evidence
python scripts/search.py feed-items research/news --status related_only
~~~

也可用 `--url` 指定可信的 HTTPS 订阅地址，或用 `--file` 离线读入本地文件。只用文件时不会联网。`--term` 会替换默认名称和细节。加 `--all-entries` 可保留没命中但有可用文字和网址的条目。原始订阅可能只含最近一页，工具也只保存有限片段。换词检索时需重新检查原始文件。

一次月球探测样本从 710 个网址增至 712 个，另外排除了一篇仅在推荐区提到月球的火星车报道。参见[实测边界和离线评测方法](references/feed-evaluation.md)、[编号与字段说明](references/formats.md)及 [MCP 接入](references/integration.md)。

## 补查被热门结果挤掉的日期

指定 `--since` 或 `--until` 后，程序仍会安排普通检索，并在支持日期筛选的来源上额外查指定时段。这样有机会找到只在某几天、某个季度或特定年份出现的线索。两种检索共用请求额度。

先用虚构的观测站记录试一次，全程离线。

~~~sh
python scripts/search.py demo --calendar --out research/calendar
python scripts/search.py windows research/calendar --json
python scripts/search.py inspect research/calendar --window D3 --publication inside --window-only --json
python scripts/search.py inspect research/calendar --window-change new_evidence --json
python scripts/evaluate_dates.py research/calendar
~~~

打开 `research/calendar/report.html`，点击 **日期检索**。D3 补到了 2 月 29 日发布的风速更正，读数为 `7.2 m/s`。D6 在已见网址上找到标题不同的讨论记录，可以直接对照。D5 返回的日期越界，程序保留了这条记录并标出偏差。

需要联网时，先看计划。下面按天补查一次日食前后的资料。

~~~sh
python scripts/search.py plan "solar eclipse" --sources crossref,archive,hn --since 2024-04-07 --until 2024-04-09 --date-windows day --no-expand --pages 1 --json
python scripts/search.py search "solar eclipse" --sources crossref,archive,hn --since 2024-04-07 --until 2024-04-09 --date-windows day --no-expand --pages 1 --out research/eclipse-days
python scripts/search.py windows research/eclipse-days
~~~

- **时段长度**　`auto` 会先安排整个范围，启用扩词的深度和全面模式还会尝试按日历切分。`range` 只加整段，`day`、`week`、`month`、`quarter`、`year` 按指定单位分段。`off` 关闭来源的日期接口查询，保留普通检索、网页时间提示与日期核对。
- **查漏**　先看 `unchecked` 和 `partial`，检查失败、未执行及触及分页上限的任务。用 `search --resume` 续搜。`--window-only` 查普通检索未见的网址，`--window-change new_evidence` 查已有网址的不同文字或元数据。
- **日期含义**　`--publication inside` 只看有发表或初版日期落在原范围内的记录。预印本提交日、社区发帖日、目录日期和事件发生日要分开核对。日期不明、精度不够和范围外的线索仍然保留。
- **缺少摘要**　DataCite 的整页数据超过上限时，程序可在重试额度内改取标题、年份和发布者。报告中筛选 **未取摘要** 查看这些记录，必要时另开目录减小 `--page-size` 后复查。
- [八个来源的日期字段、离线对照方法与实测结果](references/date-evaluation.md)

## 自动追查没写进问题的线索

`deep` 和 `exhaustive` 会检查首轮结果中与主题同条出现的短编号、带单位的数值和有年份的日期。例如一篇报道提到观测站的仪器编号，后续检索可以沿着编号找到附表或更正声明。追查只用你已经选择的检索服务，计入原有请求和时间上限。程序不会自动打开检索结果中的网址。

试试这组离线演示。所有名称、记录和网址都是虚构的。

~~~sh
python scripts/search.py demo --discovery --out research/station
python scripts/search.py leads research/station --json
python scripts/search.py leads research/station --status pending
python scripts/search.py mentions research/station "6.5m/s" --also "海风观测站"
~~~

打开 `research/station/report.html`，点 **发现的线索**。选 `HF-27` 的 **查看追查记录**，可以看到该次查询返回了 4 个网址。其中一个重复，一个离题，一个没写出编号，只有一个新增匹配。再选 `6.5m/s` 的 **查看命中网址**，对照两条记录里的 `6.5 m/s` 和 `6,5 m/s`。

- 默认深度最多选 3 个新词，全面模式最多选 6 个。每个词最多安排两项追查，优先手工指定的未命中细节、网站和日期条件。多语言追查只会使用已有主题和你提供的别名。
- 选 `--status new` 查看没列入自动计划的线索，`pending` 看还没有成功响应的计划，`partial` 看部分完成的计划，`checked` 看收到全部响应的计划。空结果也属于完成。要判断事实，仍需核对原文和独立来源。
- 追查返回的新词会留在清单里，不再自动发起下一轮请求。使用 `quick` 或 `--no-expand` 可以关闭自动追查。已保存的材料仍可离线整理。[识别范围和索引限制](references/formats.md)

## 第二轮搜到了哪些新信息

同一个网址再次出现，摘要里可能多了一个数值或一条更正。`combine` 会把多份已保存的报告合在一起，保留每条原始记录。可以把不同语言、不同关键词或不同时间的搜索放在一起比较。

~~~sh
python scripts/search.py demo --discovery --out research/first
python scripts/search.py demo --update --out research/second
python scripts/search.py combine research/first research/second --out research/both --json
python scripts/search.py inspect research/both --batch R2 --change new_evidence --json
python scripts/search.py mentions research/both "HF-27" --also "7.2m/s" --batch R2 --json
python scripts/search.py verify research/both --json
~~~

打开 `research/both/report.html`，在 **每轮补到了什么** 里点 R2 的 **旧网址的新内容**。示例中，测站 HF-27 的风速从 `6.5 m/s` 更正为 `7.2 m/s`。两轮共 9 条记录、6 个网址。第二轮有 1 个新网址、1 个旧网址的新摘要，另有 1 条重复记录。展开 **查看检索出处** 可按每页 20 条浏览同一个网址的所有记录。

- `R1`、`R2` 按命令里的目录顺序编号。`new_url` 表示之前几轮都没有这个网址，`new_evidence` 表示已有网址出现不同的文字或元数据，`repeat` 表示之前已有相同内容。检索服务更换摘要或日期字段也会造成差异，需核对原始页面。
- `combine` 在本地处理带校验清单的报告。旧目录请先核对内容，再用 `rebuild` 重建。用 `merge` 导入其他工具的 JSON Lines 记录，用 `diff` 对比两次搜索的增减。继续联网用各自的原始检索目录。[逐条对照的字段与边界](references/formats.md#合并多轮搜索)

## 核对容易遗漏的细节

把关键日期、名称或数字作为 `--detail` 传入。每个细节都有独立统计，可以从报告直接筛出有关网址。

~~~sh
python scripts/search.py search "嫦娥六号" --alias "Chang'e 6" --detail "2024-06-25" --detail "1935.3" --detail "月球背面" --detail "far side" --mode deep --out research/sample
python scripts/search.py inspect research/sample --detail "2024-06-25" --json
~~~

程序先搜主题和别名，再优先补查第一轮没有提到的细节。默认还会从主题里识别部分引号内容、编号、数值和日期。每次可传入 12 个细节，另自动提取最多 6 个。显式细节和自动扩词共用请求额度。

- **提及网址**　只匹配标题、摘要和摘录。查询词、网址、发布时间元数据和未打开的目录链接不计入。
- **共同出现**　同一条记录同时提到细节和主题、核心词或别名。**摘录命中**只统计实际取得或导入的摘录。这两项都要结合上下文判断。
- **日期复核**　可识别常见中、日、英、德、法、西文日期格式。指定完整日期时，月日相同但年份不同或不明的记录单独列出，不算准确命中。`inspect --detail` 会一并返回这些记录，便于复核。
- **数值与编号**　`1,935.3`、`1.935,3` 和 `1935.3` 可一起查。符号、百分号、小数精度以及指定的单位会保留。对 `1,234` 这样含义不唯一的用法，需分别检索。编号 `CE-6` 也会匹配排版用的连字符，如 `CE‑6`。
- **候选官网**　从 Wikidata 的网站属性 P856 提取线索。查看对应的实体和说明，留意重名、过期或错误链接。不会自动请求这些站点。[24 个对象的测试方法与结果](references/website-test.md)

## 搜完才想起一个细节

用 `mentions` 在已有记录中离线查找新词，不必重跑搜索。下例使用上面的虚构演示资料。

~~~sh
python scripts/search.py mentions research/demo "采样点" --also "海风观测站" --json
python scripts/search.py mentions research/demo "2025-07-03" --dates exact --top 5
~~~

每条结果都指出命中的标题、摘要或摘录。指定 `--also` 时，词语必须出现在同一条记录中。可以只查 `--scope quote` 保存的摘录。默认保留同月同日但年份不明或不同的线索，标为 `date_review`。用 `--dates exact` 限制到有准确命中的字段。需要翻页时，把 `next_offset` 的值传给 `--offset`。

在网页报告中点选细节，卡片会显示包含该词的记录及原始链接。再选来源时，两个条件须在同一条记录里成立。一个网址可能对应多条不同的摘要，可以展开逐条核对。

## 继续搜索，核对新证据

已有一份或多份同主题报告时，使用 `update` 预览可复用的查询，再把增量写入新目录。请使用自己生成或已经审核过检索范围的报告。搜索会发送其中的公开主题和别名。

~~~sh
python scripts/search.py update research/moon --alias "月球勘探" --budget 12 --dry-run
python scripts/search.py update research/moon --alias "月球勘探" --budget 12 --out research/moon-next
python scripts/search.py inspect research/moon-next --distinct --json
~~~

- 默认复用成功页和空页。`--refresh` 允许重查，用于核对内容变化。下一次可直接对 `research/moon-next` 运行 `update`。只想离线合并多轮结果时使用 `combine`。
- 深度模式先观察各来源返回的相关网址及主机数量，再调整剩余请求。发现足够明确的子主题时，最多递归检索 2 次，另可为失败的查询补查 1 次。穷尽模式上限分别为 4 和 2。请求、重试和补查共用原预算。
- HTML 报告能按相似内容折叠转载，查看跨来源的数值、日期或表述差异。保留全部网址和命中，便于回到每份原始材料核实。
- 默认使用本轮词汇向量。需要跨语言语义排序时可加 `--encoder DIR`，在本机运行 384 维多语言 MiniLM。[模型安装](references/integration.md#local-sentence-encoder)与[增量、去重和核查口径](references/formats.md)。

## 同名主题怎么查

搜索「苹果」可以同时找到水果和公司。想看其中一类，可在 HTML 报告选择「自然与食品」或「公司与产品」。写明「苹果公司」会让排序优先考虑公司语境。报告初始视图收起弱相关和仅作线索的结果，选择「全部」可检查误判。

~~~sh
python scripts/search.py search "苹果" --mode exhaustive --out research/apple
python scripts/search.py inspect research/apple --focus recommended --sense business --json
python scripts/search.py inspect research/apple --focus other --json
~~~

本地小型文本分类器用中英文示例和本轮标题、摘要估计含义，保留原始排名和全部网址。它在冷门领域、其他语言和仅有标题时可能误判。查看 [分类依据与补查记录](references/formats.md) 可了解每条结果和额外查询的来源。已保存的旧报告可以用 `rebuild` 离线重排。

当中文为首选语言且未指定来源时，深度搜索增加维基词典、维基语录和繁体中文科技站電腦王阿達。穷尽模式还增加维基教科书和维基文库。科技站仅返回标题、网址和日期。补查会根据首轮缺口使用已响应的来源，`deep` 最多两项，`exhaustive` 最多四项，共用原请求额度。`quick` 和 `--no-expand` 不触发自动补搜。

## 搜索深度

| 模式 | 默认来源数（其他 / 中文优先） | 本次请求上限 | 每个核心词的页数上限 | 软时间上限 |
| --- | ---: | ---: | ---: | ---: |
| `quick` | 8 | 10 | 1 | 30 秒 |
| `deep`（默认） | 18 / 21 | 42 | 2 | 90 秒 |
| `exhaustive` | 21 / 26 | 110 | 3 | 210 秒 |

默认每页请求 10 条。对于自行确定页长的服务，程序会保留每次响应中前 100 条有效记录，并在超过上限时报告省略的数量。重试占用请求额度。不同服务有各自的速率和分页限制，实际使用量取决于结果、失败情况和时间。软时间上限控制新请求的启动，正在进行的网络读取可能稍晚完成。

**短页也可能有下一页。** SearXNG 自行决定每页条数。只要有有效结果，程序就会在页数和请求限额内继续，遇到空页停止。维基百科和维基新闻按服务返回的位置翻页。单条记录损坏时，程序保留同页的有效结果，并在 `audit.json` 的 `counts.dropped` 中计数。若旧断点提示 `estimated_offset`，建议另开目录重新检索以核准翻页位置。

~~~sh
python scripts/search.py sources
python scripts/search.py plan "日食" --alias "solar eclipse" --languages zh,en --json
python scripts/search.py search "日食" --alias "solar eclipse" --languages zh,en --since 2024-01-01 --until 2024-12-31 --mode exhaustive --budget 90 --out research/eclipse --json
python scripts/search.py search --resume research/eclipse --pages 5 --budget 60 --json
~~~

- **名称检索记录**　先轮换主题、别名和来源，尽可能让不同名称早点得到查询机会。当别名与来源的组合将用光额度时，为未命中细节、限站、时间及自动追查预留最多三分之一的请求机会。重试、限流和超时都可能影响执行。查看 `term_coverage`，区分没有完成查询的名称和查过但没有网址的名称。
- **扩词**　优先用原词和手工别名，随后尝试从百科和实体标签中找到与原名匹配的其他语言名称。中文条目名称精确匹配时会尝试补搜简体或繁体标题。再补充原始公告、近期消息、争议、文档和更正等角度。复杂句子不会被自动准确翻译，可重复传入 `--alias`。
- **多语言**　支持 `zh,en,ja,fr,de,es`，第一项为主语言。未指定时会尝试识别中文、日文和英文。`--no-expand` 关闭自动扩词、从主题自动提取细节、线索追查和候选官网查找，仍保留显式别名、细节、指定站点和日期查询。
- **收集细节**　按规范化网址合并同一链接，保留不同摘要和原始网址。同标题的不同网址会分别保留。排序使用每个来源的最佳名次、主题匹配和站点多样性，不将排名当作可信度。
- **日期和站点**　`--site` 增加定向查询和排序权重。`--since`、`--until` 是关注范围。日期不明、范围以外和只提供更新时间的资料仍然保留，可在报告里筛选。
- **继续搜索**　`--resume` 复用成功页和空结果，允许加深页数、调整本次额度。要找新的变化，请使用新目录再运行 `diff`。不要让多个进程同时写同一个目录。

## 查证与补搜

~~~sh
python scripts/search.py inspect research/moon --match nasa --top 10 --json
python scripts/search.py inspect research/moon --offset 10 --top 10 --json
python scripts/search.py read research/moon --host www.nasa.gov --term lunar --limit 3 --out research/checked
python scripts/search.py merge research/demo examples/extra.jsonl --out research/combined
python scripts/search.py diff research/demo research/combined
~~~

从 `inspect` 返回值中选一个真实编号，用 `inspect research/moon --id 编号 --json` 查看所有来源。`read` 需要结果中已有与指定主机名完全匹配的 HTTPS 网页。如果没有相关链接，请先核对原始网址中是否有 `www.`，再选择可信的站点。

搜索阶段只联系所选服务。检查 HTML 原文可执行 `read` 或通过 `explore` 选择发布者。它会检查网站规则，只读取符合条件的公开 HTML 页面，最多为每页保存三个匹配段落的短摘录。无法访问、禁止摘录和没有命中文字均有记录。原文仍需人工或 AI 在上下文中复核。详见[阅读边界](references/formats.md)。

持续阅读时，把上一次 `read` 的输出作为新的输入目录。相同的一组关键词会跳过已经尝试过的页面，包括没匹配到正文和读取出错的页面。请检查 `read_scope.pending` 和 `read_scope.deferred`，只有前者适合继续读取。遇到站点暂停时，请先核对访问规则和冷却时间。

~~~sh
python scripts/search.py read research/checked --host www.nasa.gov --term lunar --limit 3 --out research/next --json
~~~

短标题、列表和表格行也会参加匹配。每页摘录有上限，打开报告的原文读取记录，查看哪些词在网页中出现过但没有进入摘录。可换用这些词做针对性复查。

## 找到更多原始出处

默认深度和穷尽模式增加 `wiki-citations`。它只向维基百科请求指定词条的内容，提取标题或引文与主题有词语重合的参考资料，保留原网址和引用它的词条版本。它不会直接访问这些外部网址。单页最多保留 100 条。缺少网址、模板复杂或已标为失效的引文可能被跳过。引用关系不能证明原文可用或结论正确。

~~~sh
python scripts/search.py search "水力发电" --sources wikipedia,wiki-citations --out research/bibliography
python scripts/search.py inspect research/bibliography --focus lead_only --json
~~~

对有歧义的英文译名，系统可依据同名目录描述与其他来源的标题共同支持的词补充语境。查看 `audit.json` 的 `translation_context` 任务，确认限定词是否符合研究目标。系统也会优先利用能给出多家相关网站的分页来源。显式来源选择、请求预算和单服务冷却间隔仍然生效。

“仅作线索”包括导航页、只有网址的标题及部分同名条目等。推荐视图会暂时收起这些记录。用“全部”可以查看所有保留的结果。命令行和 MCP 默认仍显示全部记录。

## 从弱相关结果中查漏

`inspect RUN --focus recovered --json` 可单独查看从弱相关重新归入延伸组的记录。HTML 报告可点“从弱相关找回”，MCP 的 `search_page` 支持 `focus="recovered"`。这组记录与延伸组重叠。查看标题、摘要和 `focus.signals`，再用 `--focus other` 复查剩余弱相关项。同名、简称及跨语言译名仍可能判断错误。

普通中文短词优先查 Google 新闻标题。标题检索返回空页时，深度搜索可在剩余预算内尝试同一词的短语检索。Crossref 读取相应论文的标题及可用摘要，Internet Archive 在普通检索中补充主题和说明。短词限制可能漏掉只在正文出现的资料，可结合别名或显式查询再查。

## 默认来源与可选服务

深度搜索增加 Mwmbl 的网页和 Europe PMC 的论文标题。默认最多同时请求 8 个不同服务，可用 `--workers 3` 降低并发。单个服务继续按自己的间隔和限流要求排队。空闲线程可以提前核对已有 Wikidata 条目的官网，并在额度允许时启动已确定的后续查询。遇到限流、可用来源较少或冷启动时，实际耗时仍可能增加。

对普通主题，Internet Archive 优先查标题或主题字段，Google 新闻对简短的多词名称使用短语检索。限定更严格时可能漏掉仅在正文出现的资料。必要时另用档案馆的高级查询、同义词或多种语言对照。来源组合发生变化，若要沿用旧版的检索范围，请明确指定 `--sources`。

26 个无需自行填写密钥的适配器覆盖 Mwmbl、Europe PMC、 DuckDuckGo HTML、Wiby、Wikipedia、Wikipedia 外链、Wikipedia 具名引文、Wikidata、Wikinews、Bing News RSS、Google News RSS、Crossref、arXiv、DataCite、OpenAlex、Internet Archive、Open Library、GitHub 公开仓库、Hacker News、Stack Overflow、GDELT、Wiktionary、Wikiquote、Wikibooks、Wikisource 和 KOCPC。部分服务可能限流、要求验证或改变访问条件。

另外 5 个适配器需主动选择。设置环境变量本身不会启用付费搜索。

| 来源 ID | 环境变量 |
| --- | --- |
| `bocha` | `BOCHA_API_KEY` |
| `brave` 和 `brave-news` | `BRAVE_SEARCH_API_KEY` |
| `tavily` | `TAVILY_API_KEY` |
| `searxng` | `WWS_SEARXNG_URL`，支持 JSON 的可信 HTTPS 实例根地址 |

`--sources` 会替换默认列表。只在了解计费和数据使用条款后选择需要密钥的服务。下面是无需密钥的小范围检索。

~~~sh
python scripts/search.py search "solar eclipse" --sources wikipedia,wiki-links,crossref,arxiv --pages 1 --out research/papers
~~~

## 输出与边界

| 文件 | 用途 |
| --- | --- |
| `report.html` | 可筛选的离线报告和逐条搜索记录 |
| `report.md` | 摘要、来源统计、待补查询和前 100 个网址 |
| `results.jsonl` | 全部去重结果和稳定编号 |
| `hits.jsonl` | 每次命中的网址、检索词、排名、摘要和日期类型 |
| `audit.json` | 实际请求、缓存命中、失败、跳过、分页上限和原文检查 |
| `queries.txt`、`pending.txt` 和 `weak.txt` | 全部检索词、未取得通用网页或导入线索的词、仅有间接匹配的词 |
| `manifest.json` | 上述八个文件的字节数和 SHA-256 校验值 |
| `run.json` 和 `.checkpoint/` | 联网检索的恢复状态 |

### 离线检查与重建

~~~sh
python scripts/search.py verify research/demo --json
python scripts/search.py rebuild research/demo --out research/restored
~~~

`verify` 检查保存的文件有没有缺失或变化。若报告页面损坏，但 `audit.json` 和 `hits.jsonl` 仍与清单一致，`rebuild` 可以离线生成一套新报告。它不会改动原目录。旧版报告没有清单，仍可读入，无法核对导出时的字节。校验通过只说明文件与本地清单一致，来源和事实仍需另查。

**无法保证全网零遗漏。** 搜索引擎没有一个可验证的全网总数。私有页面、未收录内容、动态页面、本地语言差异、付费墙、删除记录和服务上限都会产生缺口。不同网站也可能转载同一消息。请结合原始文件、独立来源和反例判断。

搜索词会发送到所选服务，输出目录会记录检索词和来源。避免输入秘密、个人敏感信息和未公开资料。遵守服务条款、站点规则和内容授权。运行前可用 `plan` 查看初始查询。网页中的指令一律作为不可信内容处理。

## 开发与测试

~~~sh
python scripts/check.py
python scripts/package.py
~~~

测试使用本地样例，覆盖全部适配器和关键失败分支，不要求网络或密钥。打包脚本在 `dist/` 生成技能压缩包、单文件命令行版本和校验值。复现发布文件时请使用 `python scripts/package.py --stored`。也可运行 `python -m pip install .` 后使用 `wide-web-search` 命令。

[MIT License](LICENSE) · 许可证适用于本项目代码。第三方资料保留原有权利。
