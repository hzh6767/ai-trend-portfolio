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
| `quote` / `locator` | 人工导入或读取网页后得到的短摘录和位置 |
| `fetched_at` | 收集记录的 UTC 时间。对导入行，它代表本次收录时间 |

合并时去掉常见跟踪参数，尽量保留签名参数、网址大小写、片段和有意义的查询顺序。同标题但不同链接分别保留。倒数排名融合在每个服务内只取该网址的最佳名次，每项贡献为 `1 / (60 + 最佳名次)`。展示排序再考虑标题和摘要中的主题词、日期、指定站点、同主机重复及相同标题。排名不等于事实置信度。

## 用原生搜索结果补充

JSON Lines 使用 UTF-8，每行一个对象。`url` 和 `title` 必填，附上 `quote` 时还要提供 `locator`。`source` 使用不超过 48 个字符的英文标识。这里是虚构的格式示例。

~~~json
{"url":"https://example.org/report","title":"Example report","source":"native","query":"lunar exploration","publisher":"Example","published":"2025-02-11","rank":1,"snippet":"An illustrative summary.","quote":"Example passage.","locator":"Section 2, paragraph 1"}
~~~

~~~sh
python scripts/search.py merge research/demo examples/extra.jsonl --out research/combined --json
python scripts/search.py diff research/demo research/combined --json
~~~

合并只读本地文件，保留旧目录并重算新目录里的排序和统计。每行最大 256 KiB，合并后最多 20,000 条命中。错误会指出出错文件和行号。导入的摘录来自输入文件，程序不会替它背书。

`diff` 将新网址、未再出现的网址和内容有变化的记录分开。搜索排名和网络状态都可能令某网址暂时不再出现。请勿仅凭 `not_seen` 判定页面已被删除。

## 读取原文

`read` 要求主动指定可信发布方的精确主机名。它只处理已有结果中的 HTTPS 页面，拒绝带查询字符串、其他端口、字面 IP、非公开解析地址、重定向和常见二进制文件。每次最多指定 8 个主机并选择 20 个页面，另会请求各站的 `robots.txt`。默认选 5 个页面，按站点规则和最小间隔串行读取。遇到登录表单、明确的摘录限制、抓取禁令或异常响应时保留原因。

只解析不超过 2 MiB 的静态 HTML 或 XHTML。正文抽取按可见段落近似处理，不执行 JavaScript。重叠的导航、脚注、隐藏文本和不同编码可能影响结果。`locator` 指清理后的段落序号，位置会随页面更新而变化。每页最多保留三个不超过 300 字符的匹配片段，折叠连续空白。`audit.json` 中的 `reads` 包含读取时间、匹配段落数、结果或原因，以及成功读取页面的内容 SHA-256。

已有结果中看不见页面正文时，既不能从摘要推断全文，也不能将读取失败视作消息不存在。需要时请使用有权限的浏览器或文档阅读工具核对原文。仅对自己信任的公开站点使用本地阅读命令。主机名检查不构成网络隔离，不要将此命令封装为面向不可信调用方的任意 URL 服务。

## 覆盖记录与退出码

`audit.json` 的 `jobs` 按计划记录来源、页码、状态和原因。`empty` 指合法响应中没有结果。`error` 指请求或解析失败。`skipped` 可能因为上一页已结束、额度不足、截止时间、限流、缺少配置或来源不支持短词。`no_more` 表示该服务没有下一页，不算未完成任务。`capped_jobs` 标记仍可能有更多结果的查询。没有显示“下一页”的搜索引擎也不能证明覆盖完整。

`queries.txt` 包含规划的搜索词，`pending.txt` 只列出未取得通用网页结果或外部补充记录的查询。对高风险结论应另查原始资料和更正，即使待补清单为空。

| 退出码 | 说明 |
| ---: | --- |
| 0 | 命令执行完成。有结果的运行仍可含有缺口 |
| 2 | 参数、文件或数据无效 |
| 3 | 未取得可用网址，搜索记录仍写入输出目录 |
| 4 | 启用 `--strict` 时检测到待核查项，保留报告 |
| 130 | 用户中断。可用原输出目录继续搜索 |

`--json` 在标准输出上返回一个对象。`--verbose` 的进度写到标准错误。命令行的 `--top` 只影响预览。筛选和恢复时不要手动改写 `run.json`、`.checkpoint/` 或 `hits.jsonl`。
