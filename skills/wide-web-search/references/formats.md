# 检索记录与证据边界

## 从一条结果追到每个出处

`results.jsonl` 按展示顺序写出每个网址。`id` 由规范化网址生成，方便跨次检索比对。`hits` 保存本次报告中从 1 开始的命中行号。可以用 `python scripts/search.py inspect RUN --id RESULT_ID --json` 调出它的完整记录。

`hits.jsonl` 保留原始网址、标题、摘要、来源、查询词、日期、排名和任务编号。API 返回的摘要和标题会清理标记并限制长度。解析失败、缺失标题和被截断的页会在记录中提示。这里没有整个网页的永久副本。

| 字段 | 含义 |
| --- | --- |
| `source` / `category` | 检索服务和来源类型。检索服务未必是文章作者 |
| `url` / `via` | 目标链接与发现它的上游条目。`outbound_link` 的链接目标尚未读取 |
| `query` / `angle` / `lang` | 本次检索词、查询角度和配置的语言，不代表网页正文的实际语言 |
| `published` / `date_kind` | 可用日期及其含义。`submitted` 是社区投稿时间，`updated` 是更新时间 |
| `time_match` | `inside`、`outside`、`unknown`、`uncertain` 或 `conflict`。未指定日期范围时为 `any` |
| `match_type` | 标题包含原词或别名、摘要包含、部分词匹配、没有直接词匹配，或只有外链。词面匹配不能判断事实真伪 |
| `rank` / `page` | 来源内的位置和请求页数 |
| `entity` / `website_for` | P856 目录链接关联的候选实体。合并到其他结果后仍保留出处。页面内容和归属需独立核查 |
| `detail_matches` / `date_review` | 命中的细节与年份存在疑问的同月同日记录。可能出现在同一个网址中 |
| `quote` / `locator` | 人工导入或读取网页后得到的短摘录和位置 |
| `fetched_at` | 收集记录的 UTC 时间。对导入行，它代表本次收录时间 |

合并时去掉常见跟踪参数，尽量保留签名参数、网址大小写、片段和有意义的查询顺序。同标题但不同链接分别保留。倒数排名融合在每个服务内只取该网址的最佳名次，每项贡献为 `1 / (60 + 最佳名次)`。展示排序再考虑标题和摘要中的主题词、日期、指定站点、同主机重复及相同标题。排名不等于事实置信度。

## 细节与日期

`audit.json` 的 `details` 为每个细节保留查询、语言、提及网址数、主机数、共同出现数、摘录命中数和最多 5 个样例编号。`results.jsonl` 保留所有命中网址，可用 `inspect RUN --detail 细节 --json` 翻页。返回行会包含同月同日但缺年份或年份不符的复核项，所以筛选总数可能大于准确命中数。`dates` 按观察到的日期统计不同网址数，`????` 代表未注明年份。

自动提取最多 6 个引号短语、日期、编号或数值。上限之外的候选数写入 `detail_overflow`。手工指定的 12 个细节优先。文字匹配会处理全角字符和大小写，并尽量避免英文单词或小数的局部误命中。识别年在前的数字日期、中文和日文年月日、英文及部分法德西文月份。无法可靠区分日月顺序的短数字写法不作日期换算。未提及年份时，不会凭页面的发布日期补上年份。

`--detail` 与 `--since` 的用途不同。前者检查内容里有没有出现某一天，后者按来源提供的发布日期标记时间范围。事件发生日期、报道日期和网页修改时间应分别核对。

## 用原生搜索结果补充

JSON Lines 使用 UTF-8，每行一个对象。`url` 和 `title` 必填，附上 `quote` 时还要提供 `locator`。`source` 使用不超过 48 个字符的英文标识。这里是虚构的格式示例。

~~~json
{"url":"https://example.org/report","title":"Example report","source":"native","query":"lunar exploration","publisher":"Example","published":"2025-02-11","rank":1,"snippet":"An illustrative summary.","quote":"Example passage.","locator":"Section 2, paragraph 1"}
~~~

~~~sh
python scripts/search.py merge research/demo examples/extra.jsonl --out research/combined --json
python scripts/search.py diff research/demo research/combined --json
~~~

合并只读本地文件，保留旧目录并重算新目录里的排序和统计。每行最大 256 KiB。每个外部文件最多 20,000 行。外部导入和阅读保存的摘录累计最多 20,000 条，检索来源自身返回的记录不占这个额度。错误会指出出错文件和行号。导入的摘录来自输入文件，程序不会替它背书。

`diff` 将新网址、未再出现的网址和内容有变化的记录分开。搜索排名和网络状态都可能令某网址暂时不再出现。请勿仅凭 `not_seen` 判定页面已被删除。

## 读取原文

`read` 要求主动指定可信发布方的精确主机名。它只处理已有结果中的 HTTPS 页面，拒绝带查询字符串、其他端口、字面 IP、非公开解析地址、重定向和常见二进制文件。每次最多指定 8 个主机并选择 20 个页面，另会请求各站的 `robots.txt`。默认选 5 个页面，按站点规则和最小间隔串行读取。遇到登录表单、明确的摘录限制、抓取禁令或异常响应时保留原因。

只解析不超过 2 MiB 的静态 HTML 或 XHTML。正文抽取按可见段落近似处理，不执行 JavaScript。重叠的导航、脚注、隐藏文本和不同编码可能影响结果。`locator` 指清理后的段落序号，位置会随页面更新而变化。每页最多保留三个不超过 300 字符的匹配片段，折叠连续空白。`audit.json` 中的 `reads` 包含读取时间、匹配段落数、结果或原因，以及成功读取页面的内容 SHA-256。

短标题、列表项和表格行也会参加匹配。表格单元格用制表符分隔，避免把两列数字误读成千位分组。位置编号按解析后的文本块顺序计算，`table row` 和 `heading` 表示表格行和标题。正文中的相同段落优先于页面其他区域的重复文字。

- `reads[].matched_terms` 和 `unquoted_terms` 记录匹配到的词和未进入前三个摘录的词。`omitted_paragraphs` 统计没有入选摘录的匹配文本块数。命中记录只在实际保存的摘录中查证细节，未摘录部分仅作复查提示。
- 以最近一次输出目录继续 `read`。同一组词不分先后、大小写和宽度，读过、无命中和失败的页面都保留记录并让出位置。不同词组可以重新检查正常开放的页面。
- `read_scope` 的 `eligible` 等于本次 `attempted`、可继续的 `pending` 与暂停的 `deferred` 之和。`stopped_hosts` 列出这个阅读记录中暂停的主机。请遵守站点限制和冷却时间。需要重试时，应先确认站点允许访问，再另开一次检索。

已有结果中看不见页面正文时，既不能从摘要推断全文，也不能将读取失败视作消息不存在。需要时请使用有权限的浏览器或文档阅读工具核对原文。仅对自己信任的公开站点使用本地阅读命令。主机名检查不构成网络隔离，不要将此命令封装为面向不可信调用方的任意 URL 服务。

## 文件校验与重建

导出结束时写入 `manifest.json`。清单记录八个输出文件的字节数和 SHA-256。清单不覆盖联网继续检索使用的 `run.json` 和 `.checkpoint/`。运行 `verify RUN --json` 后，`files` 按文件名列出 `ok`、`changed`、`missing`、`missing_entry` 或 `unreadable`。没有清单和清单格式不正确会分别返回 `missing_manifest` 和 `invalid_manifest`。

`inspect`、`mentions`、`merge`、`read`、`rebuild` 和 `diff` 会先核对 `audit.json` 和 `hits.jsonl`。新版导出缺少清单或这两个文件不匹配时，程序停止重新分析。派生文件有变化时可用 `rebuild RUN --out NEW` 生成新的离线目录。旧版无清单的报告仍会检查命中行数，新清单只从重建的时间开始记录。需要联网续查时请继续使用原检索目录。

## 覆盖记录与退出码

`audit.json` 的 `jobs` 按计划记录来源、页码、状态和原因。`empty` 指合法响应中没有结果。`error` 指请求或解析失败。`skipped` 可能因为上一页已结束、额度不足、截止时间、限流、缺少配置或来源不支持短词。`no_more` 表示该服务没有下一页，不算未完成任务。`capped_jobs` 标记仍可能有更多结果的查询。没有显示“下一页”的搜索引擎也不能证明覆盖完整。

一次足够大的响应可能超过请求的页长。Bing News、Google News、DuckDuckGo、Wiby 和 SearXNG 的页面长度由服务决定，每次最多保留 100 条有效记录。`extra_retained` 统计超过请求页长而保留的记录，`omitted` 统计超过处理上限的有效记录，`dropped` 统计无法使用的记录。Wikidata 和 Wikipedia 外链续页依赖服务提供的翻页位置。旧版记录中没有这个位置时会显示 `missing_cursor`，请在新目录中重新检索。遇到重复位置会显示 `repeated_cursor` 并停止循环。

`queries.txt` 包含规划的搜索词，`pending.txt` 只列出未取得通用网页结果或外部补充记录的查询。`weak.txt` 列出虽有这些线索、但未在标题摘要或摘录中匹配主题或别名的查询。对高风险结论应另查原始资料和更正，即使待补清单为空。

| 退出码 | 说明 |
| ---: | --- |
| 0 | 命令执行完成。有结果的运行仍可含有缺口 |
| 2 | 参数、文件或数据无效 |
| 3 | 未取得可用网址，搜索记录仍写入输出目录 |
| 4 | 启用 `--strict` 时检测到待核查项，保留报告 |
| 5 | `verify` 未能确认全部输出文件与清单一致 |
| 130 | 用户中断。可用原输出目录继续搜索 |

`--json` 在标准输出上返回一个对象。`--verbose` 的进度写到标准错误。命令行的 `--top` 只影响预览。筛选和恢复时不要手动改写 `run.json`、`.checkpoint/` 或 `hits.jsonl`。


## 名称检索记录

`audit.json`、命令行摘要和 MCP 的 `search_audit` 都包含 `term_coverage`。它按原词和别名分别统计成功、空结果和没有完成查询的情况，包含语言标签和实际完成查询的来源。

- `planned` 为该名称的计划任务数，`completed` 包含成功和空响应。`cached` 是其中复用的任务数。`attempts` 是本次请求次数，包含重试。
- `urls` 是相应查询实际收到的不同网址数。候选官网查询、后续人工导入和网页摘录不虚增原词查询次数。
- `status` 为 `unchecked` 时没有完成的查询，`empty` 表示完成过查询但未得到网址，`results` 表示有候选网址。同一网址可来自不同名称，因此不可直接相加。

`plan` 的 `opening_tasks` 指第一阶段计划考察的任务数。规划顺序优先轮换名称和来源，实际发送顺序还取决于可用的并发位置和服务冷却时间。检索额度属于本次执行，继续时可以调整。

## 逐条查词

`mentions RUN TERM` 的 `total` 是匹配记录条数。同一网址可有多条记录。`urls` 统计去重后的网址，`matched_urls` 为准确命中网址，`quoted_urls` 为有摘录命中的网址，`review_urls` 是包含年份待复核线索的网址。这些集合可能重叠。

`observations[].fields` 返回命中字段名和原始文字。摘录还附带 `locator`。日期的 `dates` 会分别标记 `match`、`missing_year`、`other_year`。一个字段同时提到多个年份时，`--dates exact` 仍保留含目标日期的完整字段。查询词、发布时间元数据、网址和未打开的目录链接不参加正文匹配。

- `--also` 可重复六次，所有词必须在同一条观察记录中出现。指定 `--scope` 后也只在该范围内检查附加词。
- `inspect RUN --detail TERM --json` 仍按网址分页。返回的 `evidence` 指向命中该细节的具体记录，优先选准确日期，再优先选摘录。代表网址的默认摘要可能来自另一条记录。
- `hits.jsonl` 中的 `detail_evidence` 是命中字段索引。重新载入报告会从文字重算索引。记录编号 `hit_id` 只在同一份报告中使用，跨报告请核对 `result_id` 和原始链接。
