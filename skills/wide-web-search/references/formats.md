# 检索记录与证据边界

## 从一条结果追到每个出处

`results.jsonl` 按展示顺序写出每个网址。`id` 由规范化网址生成，方便跨次检索比对。`hits` 保存本次报告中从 1 开始的命中行号。可以用 `python scripts/search.py inspect RUN --id RESULT_ID --json` 调出它的完整记录。

`hits.jsonl` 保留原始网址、标题、摘要、来源、查询词、日期、排名和任务编号。API 返回的摘要和标题会清理标记并限制长度。解析失败、缺失标题和被截断的页会在记录中提示。这里没有整个网页的永久副本。

| 字段 | 含义 |
| --- | --- |
| `source` / `category` | 检索服务和来源类型。检索服务未必是文章作者 |
| `url` / `via` | 目标链接与发现它的上游条目。`outbound_link` 的链接目标尚未读取 |
| `query` / `angle` / `lang` | 本次检索词、查询角度和配置的语言，不代表网页正文的实际语言 |
| `published` / `date_kind` | 可用日期及其含义。`submitted` 是社区投稿或预印本首次提交时间，`updated` 是更新时间 |
| `time_match` | `inside`、`outside`、`unknown`、`uncertain` 或 `conflict`。未指定日期范围时为 `any` |
| `match_type` | 标题包含原词或别名、摘要包含、部分词匹配、没有直接词匹配，或只有外链。词面匹配不能判断事实真伪 |
| `rank` / `page` | 来源内的位置和请求页数 |
| `entity` / `website_for` | P856 目录链接关联的候选实体。合并到其他结果后仍保留出处。页面内容和归属需独立核查 |
| `detail_matches` / `date_review` | 命中的细节与年份存在疑问的同月同日记录。可能出现在同一个网址中 |
| `quote` / `locator` | 人工导入或读取网页后得到的短摘录和位置 |
| `fetched_at` | 收集记录的 UTC 时间。对导入行，它代表本次收录时间 |

合并时去掉常见跟踪参数，尽量保留签名参数、网址大小写、片段和有意义的查询顺序。同标题但不同链接分别保留。倒数排名融合在每个服务内只取该网址的最佳名次，每项贡献为 `1 / (60 + 最佳名次)`。展示排序再考虑标题和摘要中的主题词、日期、指定站点、同主机重复及相同标题。排名不等于事实置信度。

## 增量搜索与请求分配

`update` 先验证输入清单，按输入顺序融合原记录。当前检索范围来自第一份报告的活动配置，新增别名、细节或显式来源以命令行参数为准。每次只提交未完成的查询或新查询。`--refresh` 可重新获取成功过的页面。历史资料不依赖隐藏断点目录，已知冷却时间仍然有效。只用自己信任的报告，校验值无法确认报告作者。

`history` 中 `reused` 包括空页，`attempts` 只计算本轮请求。`new_urls`、`updated_urls` 和 `new_hits` 分别记录新增网址、出现新证据的旧网址和新增观察。`pending`、`capped` 指本轮剩余工作和触顶任务，历史错误保留在整体审计中。`--dry-run` 不联网，不能预知返回的新词或后续页。没有新增请求时不会伪造轮次。

`routing.sources` 统计先期任务实际命中的网址、主机、空页和错误。优先保留用户指定的细节、日期和站点，优先给首轮未命中主题的免费来源尝试新语言的译名，再按来源表现轮流安排请求，减少同一来源重复占用额度。`recursive` 只跟进含原主题或已知别名的短标题，要求有百科、词典条目或跨主机重复依据。`compensation` 将可重试思路转移到已选且有响应的免费来源。递归只多走一层。`quick`、`--no-expand` 或不足两个免费来源时不启动。`queries` 给出原任务、标题位置、目标、状态和增量。两类 `new_urls` 分别与常规任务比较，彼此可能重叠，不能直接相加。

`routing.sources[].exclusive_hosts` 按先期样本统计仅该服务命中主题的主机名。这个数值会参与后续分配。译名检索先尝试不同类别，在多个来源类别都有命中时减少泛化追问。Google 新闻的加引号重复查询不再作为原词失败时的替补。主机名可以反映网址分布，不能证明独立采编。

Mwmbl 返回一整页，最多保留 100 条可用记录。Europe PMC 仅读取一页标题匹配的论文元数据，服务报告更多记录时保留分页缺口。其 `first_published` 字段来自首次发表日期或可见年份。普通主题的档案检索使用标题或主题字段，显式高级表达式、日期窗口仍使用原有语法。

## 内容分组和交叉核查

`content_group` 给出代表网址 ID、组大小、判定方式和相似度。疑似副本另带 `same_content_as`。相同标题或相近摘要可能出自转载，分组会检查数字和否定词等差异。`inspect --distinct` 和 MCP `search_page` 的 `distinct=true` 在其他筛选之后、分页之前，每组保留首个匹配项。省略此选项可以重新检查每个网址。

`corroboration` 汇总疑似副本和检查次数。`checks` 最多给出 40 个可定位的例子，优先展示不同量值、日期和措辞。`left` 与 `right` 引用网址 ID 和命中行号，`scope` 区分同网址、同源与不同主机。检查依赖可比较的原文片段，可能遗漏同义改写或混淆统计范围。`omitted` 与 `limited_hits` 提示截断情况。不同主机可能转载同一原稿，数值一致不能证实事件，差异也可能来自不同时间。

排序还会参考在多个主机重复出现的主题词及其本轮稀有程度。可选的本地 MiniLM 将余弦相似度写入 `focus.vector_similarity`，相似度达到 0.60 且没有明显语境冲突或缩写信号时可把弱相关项移到延伸组。分值不是事实概率。详见[本地模型安装](integration.md#local-sentence-encoder)。

## 同名含义和相关程度

初判较弱但有进一步依据的记录可进入 `related`。这些记录保留 `focus.recovered=true`，可在报告或 `inspect --focus recovered`、MCP `search_page` 中单独筛选。它们已经计入延伸组，不要重复计数。旧报告没有此标记时，筛选不会凭空增加结果。

- `topic_phrase` 表示标题包含完整词组，`topic_headline` 表示去掉发布者名称后标题仍有直接证据。中文词组中的短插入语可能触发 `split_phrase`，多个来源支持的简称可能触发 `short_phrase` 或 `supported_subject`。可选语义模型找回的条目带 `vector_context`。
- `ambiguous_translation` 标出自动翻译存在同形异义风险。明确给定的别名不受该项降权。栏目、间接标签和综合简报会结合路径及标题结构降低权重。所有信号均需核查原始出处。


`rrf` 和 `score` 保留来源融合和原始排序分值。`display_score` 还会考虑主题词所指的含义、标题是否直指主题、官网候选的地区、是否只有标题以及主机和标题重复情况。排序会结合括号内的类别、目录同名数量、标题是否可读及是否为用户页。标题仅有网址或下载文件名、只在摘要提及主题、明显类比或消歧的记录会降低排序权重。这些信号仅影响展示，弱相关组仍应复查。中文查询会优先考虑中文标题及中文地区的候选站点。`focus` 描述网址代表记录的分类，所有原始观察继续保存在 `hits.jsonl`。

- `audit.focus.intent` 优先取用户主题中的语境。没有明确限定时，按同名标题及候选网站描述估计，多个含义为 `mixed`，证据不足为 `unknown`。`basis` 给出依据，`contexts` 列出参与排序的含义。多主题合并时不按单一主题过滤。
- 本地分类器用英文词、中文相邻双字和内置的八类种子文本计算 TF-IDF 余弦相似度。精确标题的上下文形成当次检索的补充词向量，多主机支持的含义优先。`similarity` 是模型分数，不能解读为概率。`signals` 可含 `subject`（同名标题）、`entity_domain`（候选站点域名）、`acronym`（疑似缩写）、`different_context`（语境不符）和 `title_only`（缺少摘要）、`disambiguation`（消歧页）、`navigation`（疑似站内检索、标签目录、编辑入口或空白栏目）、`qualified_name`（更长的机构名称）和 `shared_context`（不同主机反复出现的相关词）等。模型不调用外部推理服务。
- `level` 分为 `primary`、`related`、`other`。`sense` 可选 `business`、`nature`、`software`、`culture`、`places`、`science`、`people`、`media` 和 `general`。在 `inspect` 或 MCP `search_page` 中可同时传 `focus` 与 `sense`。`focus=all` 是分页默认值，`recommended` 排除 `other` 和标有 `focus.lead_only` 的结果，也可指定单个级别。过滤后再分页，网址 ID 和命中编号不变。HTML 默认收起弱相关和仅作线索的结果，可恢复或直接查编号。
- `focus=lead_only` 单独显示证据不足的线索。它和已有级别可以重叠。标题只命中来源名、词内片段或疑似同名对象时，`signals` 可含 `publisher_only`、`fragment_match` 或 `alternate_name`。不能把线索数与三个级别直接相加。
- `wiki-citations` 记录的 `via` 指向引用出处。标题、摘引和发布者取自条目中的参考文献模板，未验证外部页面，访问日期和条目编辑日期不作发布日期。相同网址仍会合并，可从 `hits.jsonl` 核对各次观察。
- `adaptive_search` 仅在安排补搜时出现。`queries` 记录每项的触发原因、检索词、来源、请求次数、状态、命中和新增网址。触发原因包括指定站点未出现、首轮为空、缺少首选语言线索、未见官网字样、新闻不足、来源失败或缺少网页。`new_urls` 与本轮其他普通任务比较，汇总时再次去重。命中官网字样仍须核实归属。`attempts` 计请求，`completed` 包括成功返回空列表的任务。受限流、时间和请求上限影响，计划中的任务可能没有发出。

## 细节与日期

`audit.json` 的 `details` 为每个细节保留查询、语言、提及网址数、主机数、共同出现数、摘录命中数和最多 5 个样例编号。`results.jsonl` 保留所有命中网址，可用 `inspect RUN --detail 细节 --json` 翻页。返回行会包含同月同日但缺年份或年份不符的复核项，所以筛选总数可能大于准确命中数。`dates` 按观察到的日期统计不同网址数，`????` 代表未注明年份。

自动提取最多 6 个引号短语、日期、编号或数值。上限之外的候选数写入 `detail_overflow`。手工指定的 12 个细节优先。文字匹配会处理全角字符和大小写，并尽量避免英文单词或小数的局部误命中。识别年在前的数字日期、中文和日文年月日、英文及部分法德西文月份。无法可靠区分日月顺序的短数字写法不作日期换算。未提及年份时，不会凭页面的发布日期补上年份。

数字核对会识别 `1935.3`、`1,935.3`、`1.935,3`、`1 935,3` 等明确的小数写法。正负号、百分号、千分号和小数末尾的零都会保留。只写 `12` 时不会命中 `-12` 或 `12%`。带单位的条件可以匹配相同单位前有无空格的写法，例如 `12.5 kg` 与 `12,5kg`。表格内的制表符仍然分隔不同列。用 `--detail=-12.5%` 传递带负号的参数。

只有一个逗号或小数点、后面恰好三位数时，`1,234` 的含义可能随地区变化。因此它和 `1.234`、`1234` 分开查。对单位有要求时请明确写出单位并核对上下文。程序不做单位换算。原文、位置和引用链接保留在记录中。

`--detail` 与 `--since` 的用途不同。前者检查内容里有没有出现某一天，后者会安排支持的日期查询，并按来源提供的发布日期标记时间范围。事件发生日期、报道日期和网页修改时间应分别核对。

## 按来源核对日期

执行 `windows RUN --json` 读取 `audit.json` 中的 `date_search`。默认返回 30 个时段，用 `--offset` 传入 `next_offset` 继续翻页。时段编号按原始输入、开始和结束日期排列，合并报告后可能重排。没有使用来源日期接口时，列表为空。

| 字段 | 含义 |
| --- | --- |
| `window` / `window_id` | 来源实际查询的日期字段、起止日期、精度与本报告内的时段编号。`since` 和 `until` 包含两端。年级别的服务会放宽边界 |
| `window_match` | 返回的日期与来源字段匹配程度。`inside` 为落在范围内，`outside` 为越界，`uncertain` 为日期精度不足，`unknown` 为日期缺失、不可解析或语义不同 |
| `time_match` / `original_time_match` | 发表或初版日期相对用户要求的时间范围。合并报告的后一个字段沿用原检索范围。提交、提问、更新和目录日期不会替代发表日期 |
| `baseline_urls` / `urls` / `additional_urls` | 其他检索取得的网址数、来源日期检索取得的网址数、后者独有的网址数。只比较原始检索任务，导入和补读网页不计入两边 |
| `window_change` / `window_only` | 以本报告内其他检索任务为参照，逐条标为 `new_url`、`new_evidence` 或 `repeat`。`window_only` 在 `new_url` 时为真 |
| `comparison_hit_id` / `different_fields` | 从 `hits.jsonl` 取行号对应的对照记录，优先同一服务与检索词。差异字段的范围与多轮合并相同。两条记录谁先收集不影响这种比较 |
| `changes` / `updated_urls` | 按差异类型统计的记录数、在已有网址上发现不同文字或元数据的网址数。一个网址可能同时有重复和新增内容 |
| `planned` / `completed` / `empty` / `cached` | 时段内的计划任务、成功响应、其中空结果和复用的记录数。`attempts` 是最近一次执行的请求数，含重试 |
| `exhausted` / `unresolved` / `capped` | 确认到达末页后跳过的任务、执行失败或未执行的任务、来源仍有下一页却未取回的任务。后两项可能涉及相邻页，不宜相加 |

`unchecked` 表示没有成功响应。`partial` 表示已有成功响应，但还有未完成或被截断的任务。`empty` 和 `results` 对应已完成的空结果和有结果的时段。以上状态均不能推断该时段全部信息已收录。

在 `inspect`、`inspect --id` 和 `mentions` 中，用 `--window`、`--publication`、`--window-change` 组合检查同一条记录。`--window-only` 是 `--window-change new_url` 的简写。`--change` 另按之前轮次的内容作比较。两种比较的参照不同。[各来源字段与实测方法](date-evaluation.md)

### 响应过大时保留元数据

DataCite 的检索只请求标题、描述、年份和发布者。整页仍超过 3 MiB 时，若请求、时间和重试额度允许，程序会用相同的检索词、日期、页码和页长重试，去掉描述字段。下次 `--resume` 再遇到已知超限的失败任务时，会直接尝试精简字段。

- `metadata_only` 标出采用精简字段的任务和相应记录，`counts.metadata_only_hits` 给出记录数。网页报告中选 **未取摘要** 可以筛出它们。这个标签专指本次退回精简字段的情况。其他来源本身可能只有标题。
- 可复用的成功页会进入缓存。需要描述时，在新目录里用较小的 `--page-size` 复查，或阅读目标条目的原文。重试仍然超限时保留错误状态。

## 合并多轮搜索

`combine FIRST SECOND ... --out TOTAL` 按提供的顺序组合两个或更多报告。程序先用各目录的 `manifest.json` 核对 `audit.json` 和 `hits.jsonl`。旧报告要先人工核对并重建。合并不发起请求，原目录保留各自的搜索进度。合并后的目录可继续 `read` 或 `merge`，没有统一的联网检查点。

| 输出 | 读法 |
| --- | --- |
| `audit.json → batches` | `R1`、`R2` 等原始输入的配置、时间、任务数、记录数、缺口与快照标识。文件输入附两份核心文件的校验值 |
| `audit.json → collection.runs` | 每轮独立网址数 `urls`、仅当轮出现的网址数 `exclusive_urls`、本轮首次出现的网址和主机数 `new_urls`、`new_hosts`，以及旧网址中有新记录内容的数量 `updated_urls` |
| `audit.json → collection` | `shared_urls` 和 `updated_urls` 在整份报告中按网址去重。`variants` 按网址统计不同内容再求和 |
| `results.jsonl` | `batches` 记录网址来自哪些输入，`updated_in` 列出旧网址出现新内容的轮次。每个服务仍只用最佳名次参与排序 |
| `hits.jsonl` | `batch` 和 `original_hit` 定位原始输入与行号。`id` 是合并后的行号。任务编号带轮次前缀，避免不同轮次相同查询的记录串在一起 |
| `hits.jsonl → contribution` | `new_url` 为前面几轮从未出现的网址。旧网址的记录分为 `new_evidence` 和 `repeat`，分别表示前几轮没有、已有相同内容 |

导入知识库时，用 `collection_id`、`batch` 和 `original_hit` 一起定位记录。`collection_id` 与 `audit.json` 里的 `collection.id` 一致，根据各轮快照及其顺序生成。相同输入按原顺序重建后保持一致。增加或调换输入会得到新编号。它便于区分不同报告里的同名轮次，不能用来验证来源。

内容比较使用 `title`、`snippet`、`quote`、`locator`、`publisher`、`published`、`date_kind` 和 `via`，字段清单见 `collection.evidence_fields`。仅检索服务、查询词、采集时间或排名不同不产生新的内容。首轮所有记录都标为 `new_url`。同轮的相同网址只对照此前各轮，统计新增网址时仍只计一次。`new_variants` 统计本轮首次出现的不同内容，包含新网址和旧网址。报告中的两条对照样例优先选同一来源、同一查询的记录。对照结果不能证明网页曾被修改，也不能证明转载互相独立。

- `inspect TOTAL --batch R2 --change new_evidence --json` 按网址翻页。`matching_hit`、`matching_observations` 给出第一条匹配记录和符合条件的记录数。代表网址的标题和摘要可能来自其他轮次。`--id` 可以搭配 `--batch`、`--change` 查看原始记录，不能同时使用 `--detail` 或 `--match`。
- `mentions TOTAL TERM --also OTHER --batch R2 --json` 按命中记录翻页。词语和筛选条件须在同一条记录中成立。别把两个版本的说法拼成一条证据。
- 不同检索范围的合并报告以首份主题命名，保留各轮名称、细节、站点、语言和来源。日期范围不同会标记 `mixed_dates`，原检索的日期归类保存在 `original_time_match`，不强加共同日期范围。
- 再次组合会依次展开原有输入、重编轮次并重算相对增量。重复提交同一个快照会被拒绝。对已合并的报告做后续导入或阅读会分别追加 `merge` 或 `read` 轮次。请保留输入目录，按各轮记录的时间和访问范围复查。

## 用原生搜索结果补充

JSON Lines 使用 UTF-8，每行一个对象。`url` 和 `title` 必填，附上 `quote` 时还要提供 `locator`。`source` 使用不超过 48 个字符的英文标识。这里是虚构的格式示例。

~~~json
{"url":"https://example.org/report","title":"Example report","source":"native","query":"lunar exploration","publisher":"Example","published":"2025-02-11","rank":1,"snippet":"An illustrative summary.","quote":"Example passage.","locator":"Section 2, paragraph 1"}
~~~

~~~sh
python scripts/search.py merge research/demo examples/extra.jsonl --out research/combined --json
python scripts/search.py diff research/demo research/combined --json
~~~

合并只读本地文件，保留旧目录并重算新目录里的排序和统计。每行最大 256 KiB。每个外部文件最多 20,000 行。外部导入、阅读摘录和订阅补查累计最多 20,000 条，检索来源自身返回的记录不占这个额度。错误会指出出错文件和行号。导入的摘录来自输入文件，程序不会替它背书。

`diff` 将新网址、未再出现的网址和内容有变化的记录分开。搜索排名和网络状态都可能令某网址暂时不再出现。请勿仅凭 `not_seen` 判定页面已被删除。

## 自动补查与续查

`explore 主题 --publisher 主机 --out RUN` 完成检索后，尝试读取所选主机的访问规则、首页、订阅、站点地图和文章。只用给定的精确主机，最多 4 个。`--site` 只影响检索偏好。检索阶段的 `--budget` 和 `--deadline` 与补查阶段分开。默认只执行一轮。每站至多一次规则检查，每轮每站至多一次首页和两个订阅。另有全局 `--map-files` 默认 4 份、上限 12 份，及 `--read-pages` 默认 6 页、上限 20 页。两项均可设为零。`--pdf-files` 另计 0 至 4 份，默认 0。`--pdf-pages` 默认每份 12 页，范围 1 至 40。`--publisher-timeout` 默认 10 秒，可取 1 至 30 秒。超时按单次套接字操作计算，整轮还包括站点间隔、解析和写入时间。

`--publisher-rounds` 可以设为 1 至 8 轮。上述各项文件和页数上限按轮计算。`plan` 的 `publisher_plan.request_bound` 给出全部轮次的保守请求上限，按主机数加上轮数乘以每轮额度计算。每轮额度为主机数的三倍，加上站点地图、文章和 PDF 的上限。预览只列出首轮已知的候选。后续轮次复用访问规则、等待间隔和停止记录。

继续下一轮前，命令行版会把完整中间报告保存到 `RUN/rounds/01`、`RUN/rounds/02` 等目录。一次命令最多生成七份额外报告。进程内最多复用四份 PDF，每份最大 12 MiB。`pdf_reads[].reused` 表明是否沿用同一网址已下载的文件，`downloaded_at` 记录该份文件的下载时间。原始 PDF 不会写入中间报告。再次启动需要重新下载。

首次检索的服务端结果单独保存在 `RUN/providers`，可用 `search --resume RUN/providers` 继续。外层报告保留自动补查记录。`plan --from RUN --publisher 主机 --json` 在本地核对核心文件并预览现有候选。`article_preview` 受本轮页数和剩余记录空间限制，`pages_outside_preview` 包含暂缓路径。`explore --from RUN --publisher 主机 --out NEXT` 接着查发布者，不重复检索服务。请保持检索词及次序不变。更换用词可能重读材料。原有订阅检查若未保存首页文章链接，程序会单独读取一次首页。没有自动补查记录的旧报告可能缺少用于比较的词表。

`--term` 只替换发布者补查词，每词最多 120 字符，最多 48 个。缺省时优先使用原始名称和细节。续查自动沿用上一轮显式用词，合并报告中的导入轮次除外。发现多个网址锚点指向同一篇文章时，按实际请求路径合并。在所选站点间轮换，优先尝试有匹配线索的文章，兼顾此前未查的词和发现渠道。检索词本身不作为命中证据。读过、未命中或读取出错的页面在相同用词下不再占据下一轮的名额。

| 数据 | 口径 |
| --- | --- |
| `audit.json` 的 `explorations` | 按执行或输入顺序记录每一轮。`plan.request_bound` 为本轮发布者请求上限。`by_host` 记录访问规则检查、内容请求及各环节计数。合并时 `batches` 标明原范围，页数和新增数保留当时的口径 |
| `exploration` / `exploration_count` | 命令行 JSON 中的最后一轮记录和总轮数。手动补充之后，请用 `plan --from` 再看当前队列 |
| `exploration.sequence` | 仅在连续补查时出现。`round` 和 `limit` 是本次序号和上限。`round_requests`、`total_requests` 和 `request_bound` 分别为当轮请求数、累计请求数与本次上限。`new_urls`、`new_observations`、`pdf_reused` 为本次累计值。`reason` 可能是 `continue`、`round_limit`、`no_progress` 或下列站点状态。仍需逐站核对 |
| `term_checks[].pdf` | 当轮涉及 PDF 时，分别列出 `matched_pages` 命中页数、`quoted_pages` 已摘录页数、`excerpts` 每页一条原文引用。文件校验值和物理页码相同的重复读数只计一次。只统计此轮官网补查中的 PDF |
| `exploration_coverage.quoted_pdf_pages` | 跨轮有摘录的 PDF 页数。`with_any_excerpt` 和 `without_any_excerpt` 合并网页与 PDF 统计关键词覆盖。旧字段 `with_excerpts` 和 `without_excerpts` 只统计网页。以前版本不含这项 PDF 分轮统计 |
| `by_host[].next_step` | `continue` 表示按当前限额仍有工作。`stage_disabled` 表示待查环节上限为零。`storage_limit` 表示空间不足。`stopped` 表示已停止该站访问。`queue_empty` 表示已知队列已空，另查 `map_locations_checked` 确认是否检查过地图声明 |
| `term_checks` | `leads` 是当前候选中有线索的页数。`targeted` 为其中已尝试读取的页数，`unopened` 为其余页数。`in_text`、`with_excerpt`、`outside_excerpts` 只统计本轮读取的文章。打开后才发现的词可能没有先前线索 |
| `excerpts` | `result_id` 指向网址，`hit_id` 指向这份报告中确切的摘录行。`combine` 会重排记录号并更新引用。重建时核对行号、网址编号、词和输入范围 |
| `exploration_coverage` | 跨轮按请求路径统计有摘录的页数。`terms` 中按词列出检查轮数、有线索的轮数、正文命中轮数、有摘录的轮次和 `first_excerpt`。汇总只计每轮自动补查时检查的检索词 |
| `reads` | 自动补查页带有 `discovery_channels` 与 `target_terms`。读取成功后的 `matched_terms` 表示正文匹配，`unquoted_terms` 表示正文找到但未进入摘录的词 |

`space_left` 是 20,000 条补充记录额度中的剩余名额。新文章按可容纳三段摘录预留。`discovery_paths_excluded` 统计首页、订阅文件等发现入口占用的候选路径，避免拿文章预算重复检查它们。`errors` 按环节计，首页读取失败导致的列表缺失只计一次。`map_locations_checked` 表示曾按这组词尝试检查地图声明，成功与否请查 `sitemap_checks`。

## 核对发布者订阅

`feeds RUN` 会读取报告并生成新目录。`--file` 对应本地文件，`--url` 对应明确指定的可信公开 HTTPS 订阅地址，`--publisher` 对应可信官网主机名。参数可重复，合计最多 8 个输入，其中官网最多 4 个。只提供文件时不会联网，报告不记录本地文件路径。仅使用可公开的订阅，条目标题和链接会写入报告。

官网发现先检查 `robots.txt` 和首页的访问限制，读取声明了类型的替代链接及符合订阅路径特征的普通链接。仅使用同一精确主机上的 HTTPS 地址，不含查询、用户名、密码或锚点，不跟随重定向。先给每站一个机会，再选第二个。每站最多 2 份，每次连同显式文件和订阅地址最多检查 8 份。`publisher_checks` 记录 `selected`、`already_supplied`、`pending`、`excluded` 和超过候选列表上限的 `omitted`。程序不执行网页脚本，不访问条目链接、图片、附件或后续页。请按访问规则和冷却时间决定能否继续。

每份订阅最多 2 MiB，按源文件顺序检查前 2,000 个条目。支持 RSS 2.0、RSS 1.0/RDF、Atom 和 JSON Feed 1/1.1。优先读取 UTF-8。XML 和 HTML 中明确声明的部分旧编码也可用，包括 GB2312、GBK、GB18030、Big5、Shift_JIS 与 EUC-JP。报告保存实际解码器 `encoding`、内容 SHA-256 和检查时间。XML 文档类型声明会被拒绝。

默认优先使用用户给出的名称和细节，最多 48 个不同的词。`--term` 每个最多 120 字符，并替换这组默认词。程序先查标题和可读字段，再截取最多三个各不超过 300 字符的连续片段。折叠空白后保留最长 500 字符的标题，检查清单预览最长 240 字符。`feed.field`、`start` 和 `length` 对应处理后的文本字段及位置。片段来源是订阅发布的内容，不能当作已读完整原文的引文。`--all-entries` 允许保留未命中但具有网址和可读文字的条目，同样遵守摘要上限。

| `feed-items --status` | 核对内容 |
| --- | --- |
| `matched`、`kept_unmatched` | 命中且收录，或因 `--all-entries` 而保留 |
| `no_match`、`related_only` | 未命中，或仅在推荐区找到相关线索 |
| `no_url`、`no_text`、`over_limit` | 网址无效、无可读文字或超出记录容量 |
| `unretained` | 有匹配文字却无法进入结果的条目 |
| `partial_text`、`unread_content` | 只保留片段，或 Atom 正文需外部读取或格式不支持 |
| `withheld`、`related` | 排除了跳转代码，或在推荐区发现线索 |

前三行的状态互斥，其余筛选可与原状态重叠。`feed_coverage.term_matches` 包含未能收录的直接匹配，`matched` 只算已收录的直接匹配，`kept` 还包含保留的未匹配条目。`remaining` 统计没检查的条目，`has_more` 记录源文件给出的下一页提示，`unrepresented` 记录超出片段容量的匹配词。最多展示 5 条匹配的推荐链接，`remaining_related` 指其余数量。导航和推荐区识别依赖 HTML 结构，排版复杂时应人工确认。

`F1#2` 表示报告内第一个订阅源的第二个条目。合并后可用 `R2/F1#2`。`feed-items`、`inspect` 和 `mentions` 均接受 `--feed`，后两者还可用 `--feed-change` 筛选。`new_url`、`new_evidence` 和 `repeat` 比较本报告的全部非订阅记录，与按输入顺序比较的 `--change` 分开计算。只改动条目位置不会造成正文变化。`hit_ids` 指向 `hits.jsonl`。多条记录可能共用网址，筛选时请读 `matching_hit`，并用 `inspect --id` 核对其他记录。

参阅[离线评测](feed-evaluation.md)和 [MCP 接入](integration.md)。

部分 RSS 发布模板把相邻的 XML 命名空间声明粘在了一起。只有严格解析失败后，程序才会在根元素起始标签的相邻命名空间声明之间尝试补空格，并重新严格解析。成功时 `namespace_spaces` 记录补入数，`feed_recovered` 标出这次处理。摘要校验值仍按收到的原始字节计算。其余错误详见各订阅记录。

## 核对列表页链接

`headlines` 检查 1 至 4 个选定的 HTTPS 列表页。`--url` 联网读取，`--snapshot 页面网址 文件` 用页面网址解析相对地址。只用快照时不会联网。`feeds --publisher HOST --headlines` 会复用获取订阅入口时读取的首页。即使没有公开的订阅源，也能检查该页的链接。

~~~sh
python scripts/search.py headlines RUN --snapshot https://example.org/news/ news.html --term 月球 --term Moon --out research/list
python scripts/search.py headline-items research/list --status candidate --json
python scripts/search.py inspect research/list --headline "H1#3" --json
~~~

这里的 `RUN`、原页面地址、文件和编号要按自己的资料替换。`H1#3` 表示这一页原始 HTML 中第 3 个带 `href` 的超链接，合并报告后可能是 `R2/H1#3`。排除项也占原始序号。`headline-items` 输出的 `next_offset` 为数字时，用 `--offset` 继续。它只翻阅已保留的匹配项。

| 字段 | 核对方法 |
| --- | --- |
| `headlines[].url`、`sha256`、`encoding` | 检查页面来源、所处理字节的摘要和编码。快照网址由调用方声明 |
| `anchors`、`examined`、`skipped` | 总链接数等于已检查数加隐藏、缺少标签、禁止跟随或下载类链接数 |
| `matches`、`remaining`、`omitted_matches` | 按位置数命中。`remaining` 是未保留的位置数，`omitted_matches` 按原因分类 |
| `candidate_urls`、`urls`、`unindexed_urls` | 分别表示该页发现的不同候选网址数、已收录数、未收录数。相同网址可以在不同页面重复出现 |
| `field`、`terms`、`other_labels` | 区分可见链接文字、无障碍名称、标题属性、图片说明。最多保存四段相关文字。`matched` 列出命中词，`not_shown` 提示未显示的部分 |
| `read_status`、`first_excerpt` | 区分待读、暂缓、失败、无匹配、仅查过其他词和已保存摘录。`shared_page` 表示另一个网址与当前网址共用请求路径，摘录位置需另行核实 |
| `term_checks` | 按已经执行的正文检索区分 `quoted`、`outside_quotes`、`no_match` 和 `unchecked`。不同时间的页面内容可能变化 |

静态 HTML 每页最多 2 MiB。程序不执行脚本，无法根据外部样式表判断所有链接的可见性。导航区、站外网址、带查询参数的地址、非 HTTPS 和部分非网页格式单独标记。追踪参数会先按网址规则清理。命中词出现在链接里，只能作为线索，不能作为目标页引文。

默认每页保留 500 个匹配位置。优先保留不同的同主机候选网址，再保留重复候选、站外链接和其他位置。原始编号不变。若有截断，使用相同的原始报告和原始快照，另选输出目录，以 `--max-matches 5000` 提高上限。单次页数乘以这个上限不能超过 20,000。报告中的补充记录另有总量限制。

### 按原始编号读正文

确认属于可信发布者后，使用实际候选编号和完整主机名。下方第一条命令访问该主机，第二条离线检查仍未核对的词。

~~~sh
python scripts/search.py read research/list --host example.org --headline "H1#3" --out research/article
python scripts/search.py headline-items research/article --status unchecked --json
~~~

`read` 默认沿用列表页的检索词。重复使用 `--term` 可改为只查特定细节。不得把全文未读取、只查过其他词或没有摘录解释为原文否定某个事实。

## 核对站点地图

先选择与任务相关、可信的公开主机，或提供已保存的地图。以下示例分别展示离线检查、在线检查和续查。将 `RUN` 换成已有的检索目录。`--snapshot` 后的第一个参数是文件的原始 HTTPS 网址，第二个参数是本地路径。

~~~sh
python scripts/search.py sitemaps RUN --snapshot https://example.org/map.xml map.xml --term Moon --out research/saved-maps
python scripts/search.py sitemaps RUN --host science.nasa.gov --term "lunar eclipse" --term eclipse --max-files 2 --out research/first-maps
python scripts/search.py sitemap-items research/first-maps --queue --json
python scripts/search.py sitemaps research/first-maps --host science.nasa.gov --resume --max-files 1 --out research/next-maps
python scripts/search.py sitemap-items research/next-maps --matched-term "lunar eclipse" --json
~~~

### 入口、范围与续查

- `--host` 只检查该主机 `robots.txt` 声明的入口。`--url` 可指定确切的公开 HTTPS 地图。入口与子文件都遵守发布者访问规则和请求间隔。程序不会猜测常见文件路径，不跟随跳转或跨主机子文件。缺少入口、空地图、读取错误和主机暂停分别记录。
- `--snapshot` 只处理本地文件。离线索引中的子文件不会加入在线队列。要检查这些文件，需另外提供快照或明确指定在线入口。
- 每次接受 1 至 8 个输入。`--max-files` 默认为 4，可设 1 至 12，索引也占一个名额。优先检查指定文件，自动队列在不同主机间轮换。每个文件最多接收 12 MiB，gzip 展开后也有 12 MiB 上限。解析 UTF-8 的 XML 和每行一个网址的文本。每个文件最多 50,000 条记录，XML 最多 24 层和 500,000 个元素。超出解析上限的文件记为失败，不用残缺结果代表完整文件。
- 每份声明或索引最多保留 2,000 个入口位置。每轮检查时按实际请求网址和检索词序列去重。`sitemap-items --queue` 列出尚未访问的文件和相应的词，包括待检查与暂缓的记录。`sitemaps --resume` 需要再次指定主机，沿用原词和原队列，把结果写入新目录。已经尝试的失败文件不会反复请求，主机暂停会延续到后续补查。检查访问限制后再考虑新一轮。
- 默认每个文件最多保留 500 个匹配位置，`--max-files` 乘以 `--max-matches` 不得超过 20,000。合并前的单次报告还有补充记录上限。索引只列子文件，文章位置来自普通地图。同一网址在多个位置出现时，位置数与去重网址数会不同。

### 位置与证据

| 字段 | 读法 |
| --- | --- |
| `sitemap_checks` | 入口声明的检查时间、网址、数量和未保留原因。`audit.json` 还包含保留的 `roots` |
| `sitemaps[].ref` | 原始文件编号。`M1#3` 指原文件第 3 条，合并报告可用 `R2/M1#3`。编号不因过滤而移动 |
| `format`、`gzip`、`sha256` | XML 类型或文本、是否 gzip 和接收字节的校验值。本地网址由提供者指定 |
| `entries`、`examined`、`skipped`、`warnings` | 原始条目数、可检查位置数、跳过原因和日期等格式提示 |
| `children`、`omitted_children` | 子文件位置和未保留的数量。`map_status` 区分离线、排队、暂缓、已查与失败 |
| `items`、`remaining`、`unindexed_urls` | 已保留的匹配位置、未保留的位置数、该文件内未进入结果的不同候选网址数 |
| `field`、`other_labels`、`not_shown` | 首个命中字段、其他匹配文字和预览之外的命中词。路径分词与保留编号的路径仅用于发现候选 |
| `news_published`、`lastmod` | 新闻声明的发布时间与最后修改时间。`_local` 为真时原始时间没有时区。只有新闻发布时间可提供发布日期 |
| `sitemap_coverage` | 待查文件、暂缓文件、未处理子文件、错误和待读文章的分项统计 |

`sitemap-items RUN --sitemap "M1#3"` 可检查一条实际保留的位置。确认目标属于选定主机后，可用 `read RUN --host HOST --sitemap "M1#3" --out NEW` 打开符合条件的文章。子文件不是文章。按 `--status pending`、`--status unchecked` 或 `--status quoted` 复核进度。文件里的标题、日期与路径不会充当页面摘录。

### 按词检查保留情况

`headline-items` 和 `sitemap-items` 都接受 `--matched-term TERM`。它只选择原先实际命中这个词的位置，也包含其他标签中的匹配。配合 `read --sitemap M1` 或 `read --headline H1` 使用时，正文默认只检查这个词。另加 `--term` 可以指定正文检索词。默认采用原报告的名称和细节，最多 48 个词。新一轮文件检查可以重复传入 `--term` 换词。

`term_counts` 按文件和检索词统计原始匹配位置 `matches`、保留位置 `retained`、符合条件的位置 `eligible`、已收录位置 `indexed`、未收录候选位置 `unindexed` 以及在对应文章的已存摘录中命中该词的位置 `quoted`。多个词可命中同一位置，不能把各词计数直接相加。有截断且没有原始逐词计数的旧报告会留空。

达到上限时，先按不同候选网址分配位置，再尝试在不减少不同网址数和原有命中词集合的前提下覆盖更多检索词。最多 14 个候选位置时可以枚举同等容量的选择，更长的列表使用有限候选进行选择，仍可能遗漏。若有缺口，回到原始快照单独检查相应的词或提高保留上限。[离线评测](sitemap-evaluation.md)

### 按发现途径汇总

`publisher_coverage` 以本报告中订阅、列表页、站点地图与原文摘录之外的记录为基线。`known` 是这些发布渠道也找到的基线网址。其余网址在下方七组中只计一次，合计为 `additional_urls`。

| 发现渠道 | `--publisher-group` |
| --- | --- |
| 仅订阅、仅列表页、仅站点地图 | `feed_only`、`headline_only`、`sitemap_only` |
| 仅订阅和列表页、仅订阅和站点地图、仅列表页和站点地图 | `both`、`feed_sitemap`、`headline_sitemap` |
| 三个渠道共同发现 | `all_three` |

`inspect` 和 `mentions` 接受上述值，也可以用 `additional` 查看全部新增，或用 `known` 查看重叠。分组针对整个网址，其余条件须在同一条记录上同时成立。新增网址再按资料完整程度分为有页面摘录、仅有订阅摘要、仅有订阅标题和只有链接线索，分别见 `additional_with_excerpt`、`additional_with_summary`、`additional_title_only` 和 `additional_link_only`。各渠道单独统计的新增数不能直接相加。

## 读取原文

`read` 要求主动指定可信发布方的精确主机名。它只处理已有结果中的 HTTPS 页面，拒绝带查询字符串、其他端口、字面 IP、非公开解析地址、重定向和常见二进制文件。每次最多指定 8 个主机并选择 20 个页面，另会请求各站的 `robots.txt`。默认选 5 个页面，按站点规则和最小间隔串行读取。遇到登录表单、明确的摘录限制、抓取禁令或异常响应时保留原因。

只解析不超过 2 MiB 的静态 HTML 或 XHTML。正文抽取按可见段落近似处理，不执行 JavaScript。重叠的导航、脚注、隐藏文本和不同编码可能影响结果。`locator` 指清理后的段落序号，位置会随页面更新而变化。每页最多保留三个不超过 300 字符的匹配片段，折叠连续空白。`audit.json` 中的 `reads` 包含读取时间、匹配段落数、结果或原因，以及成功读取页面的内容 SHA-256。

短标题、列表项和表格行也会参加匹配。表格单元格用制表符分隔，避免把两列数字误读成千位分组。位置编号按解析后的文本块顺序计算，`table row` 和 `heading` 表示表格行和标题。正文中的相同段落优先于页面其他区域的重复文字。

- `reads[].matched_terms` 和 `unquoted_terms` 记录匹配到的词和未进入前三个摘录的词。`omitted_paragraphs` 统计没有入选摘录的匹配文本块数。命中记录只在实际保存的摘录中查证细节，未摘录部分仅作复查提示。
- 以最近一次输出目录继续 `read`。同一组词不分先后、大小写和宽度，读过、无命中和失败的页面都保留记录并让出位置。不同词组可以重新检查正常开放的页面。
- `read_scope` 的 `eligible` 等于本次 `attempted`、可继续的 `pending` 与暂停的 `deferred` 之和。`stopped_hosts` 列出这个阅读记录中暂停的主机。请遵守站点限制和冷却时间。需要重试时，应先确认站点允许访问，再另开一次检索。

已有结果中看不见页面正文时，既不能从摘要推断全文，也不能将读取失败视作消息不存在。需要时请使用有权限的浏览器或文档阅读工具核对原文。仅对自己信任的公开站点使用本地阅读命令。主机名检查不构成网络隔离，不要将此命令封装为面向不可信调用方的任意 URL 服务。

## PDF 文档

`pdf-items RUN --json` 离线整理检索记录、已收录的列表链接、站点地图和已读文章里发现的公开 PDF。片段中的页码不产生新文件。同主机的网页检查最多另存 128 个附件链接，优先保留文件名或标签相关的链接。`omitted_links` 是历次页面检查超过上限的链接数，同一页补查后可能重复累计。

- `--id D…` 展开该文件的读取记录。`--matched-term 词` 查实际命中的词，不能补查当时未搜的其他词。`--needs-context` 只看最近输入版本中的未摘录和边缘命中。`--unquoted` 仅列未摘录的命中。指定文件或检索词后，`term_pages` 提供页内统计。
- `pdfs RUN --publisher HOST --limit 1 --pages 12 --out NEW` 在选定的精确主机上继续。最多选 4 个主机，每轮最多 4 个文件。`--url` 限定一个公开 HTTPS PDF，不能包含查询参数。站点停访、访问规则、等待间隔和摘录限制与网页读取共享。普通 `search` 不下载附件。
- 离线来源用 `--url URL --file FILE` 或 `--url URL --text TRANSCRIPT`，与 `--publisher` 互斥。地址只用于注明出处。分页文字使用 UTF-8，换页符为 `\f`，连续两个换页符表示中间有空白页。保留全部空白页，避免后续页码错位。
- `--term` 可重复，最多 48 个，每个不超过 120 个字符。缺省时沿用检索主题及细节。相同输入、读取方式和词组会从首个缺页继续。顺序、大小写和全半角差异不改变词组。`--first-page` 可手动选择物理页码。
- 普通读取每次最多保留 8 条、每条至多 300 字符。`--recover N` 按最近版本的未覆盖位置选择一个页段，最多补 N 条，可取 1 至 64。目标会包括两侧可用文字未各保留 24 字符的边缘命中，遇到原页边界时取已有部分。这个范围不保证包含完整语义。文件校验值、页面文字或匹配数有变化时停止自动补查。
- 单点复查使用 `--url URL --term 词 --first-page 页码 --occurrence 序号`。页码和出现序号都从 1 开始，按本次提取顺序计。同一网址可能返回不同版本。保留各次校验值并对照原页。

| 记录 | 含义 |
| --- | --- |
| `pdf_coverage.items` | 每个网址一个 D 编号，附最早 8 条出处、历次读取编号、检查页数和 `next_page`。文档状态为 `pending`、`partial`、`read`、`no_match`、`needs_text`、`deferred` 或 `error`。页码进度与摘录覆盖单独统计 |
| `pdf_reads` | P 编号对应一次文件检查，保留输入方式、SHA-256、页段、空白页、截短页、匹配页、原始词组、命中区间和摘录行号。输入为分页文字时，校验值针对所提供的文字字节 |
| `matched_occurrences` | 最近文件版本中已查的词与页内位置总数。不同词分别计数。相同页文字和词的重复检查按序号合并。`variant_pages` 标记同一份文件里有不同提取结果的页码 |
| `missing_occurrences` / `edge_occurrences` | 完全没有摘录的命中数、只有边缘摘录的命中数。`next_context` 指向第一个可补查的位置。`next_occurrence` 只指未摘录的位置 |
| `term_pages` | 对每个文件版本、词、页码和页面文字校验值，给出总数、已摘录数、带相邻文字的数量、首个缺失和首个需补上下文的序号 |
| `kind=pdf_excerpt` | 引文、物理页码、清理后文字位置和 `pdf` 对象。`offset` 从 0 起算，`ordinals` 与 `context_ordinals` 为页内从 1 开始的闭区间。合并报告后 `ref` 可能变成 `R2/P1` |

二进制读取需要系统路径中的 `pdfinfo` 和 `pdftotext`。请使用更新过的 Poppler，并在适合处理外来文档的受限环境中检查不熟悉的文件。单份文件最多 12 MiB，总页数不超过 100,000。单次提取结果或整份分页文字最多 6 MiB。每页只检查开头 200,000 字符。每次 Poppler 调用最长执行 15 秒。只有显式选择 OCR 时才会在本地调用 Tesseract，单次识别限时 20 秒。分栏、表格、连字符、页眉、扫描件和未能提取的图表都可能掩盖信息。详见[离线测试与标注口径](pdf-evaluation.md)。

### 图片识别

给 `pdfs` 选择 `--ocr LANG` 或 `--ocr-all LANG`，后者会保留原文字层并核对整页图像。`explore` 中的对应参数为 `--pdf-ocr LANG` 和 `--pdf-ocr-all LANG`。两种模式每轮每份文件最多检查 8 个物理页。单次下载可能对应多个 P 编号，分别记录可复制文字和不同分辨率的识别结果。每种读法默认最多保留 8 条摘录，补查沿用 `--recover` 的额度。详见[示例和实测](ocr.md)。

| 字段 | 用途 |
| --- | --- |
| `pdf_reads[].ocr` | 引擎、语言模型、是否整页识别和逐页记录。`edge` 是图像长边像素数。逐页状态为 `text`、`empty` 或 `error`。`crosschecked` 表示尝试过另一种尺寸的页码。`compared_to` 指向同批次的首次识别记录，只列出页内命中次数增加的词 |
| `pdf.ocr` | 机器摘录随附的语言、尺寸、页面文字校验值、全页词元总数与置信度低于 60 的数量。`disagreement` 可为 `text`、`numbers` 或 `empty`，分别表示文字有差异、数字序列不一致或只有一次读到了文字 |
| `pdf_coverage.items[].ocr_number_pages` | 最近一版中两次读到的数字序列有差异的页码。可能是栏序、页脚或日期变化，需对照原页。两次读法相同也不能证明数字正确 |
| `ocr_only_urls` | 当前查词范围内，只在机器摘录中找到这个词的网址数。`mentions --ocr exclude` 会排除所有机器摘录。`--ocr only` 只查看机器摘录 |

## 文件校验与重建

导出结束时写入 `manifest.json`。清单记录八个输出文件的字节数和 SHA-256。清单不覆盖联网继续检索使用的 `run.json` 和 `.checkpoint/`。运行 `verify RUN --json` 后，`files` 按文件名列出 `ok`、`changed`、`missing`、`missing_entry` 或 `unreadable`。没有清单和清单格式不正确会分别返回 `missing_manifest` 和 `invalid_manifest`。

`inspect`、`mentions`、`leads`、`combine`、`merge`、`read`、`feeds`、`feed-items`、`rebuild` 和 `diff` 会先核对 `audit.json` 和 `hits.jsonl`。新版导出缺少清单或这两个文件不匹配时，程序停止重新分析。派生文件有变化时可用 `rebuild RUN --out NEW` 生成新的离线目录。旧版无清单的报告仍会检查命中行数，新清单只从重建的时间开始记录。需要联网续查时请继续使用原检索目录。

## 覆盖记录与退出码

`audit.json` 的 `jobs` 按计划记录来源、页码、状态和原因。`empty` 指合法响应中没有结果。`error` 指请求或解析失败。`skipped` 可能因为上一页已结束、额度不足、截止时间、限流、缺少配置或来源不支持短词。`no_more` 表示该服务没有下一页，不算未完成任务。`capped_jobs` 标记仍可能有更多结果的查询。没有显示“下一页”的搜索引擎也不能证明覆盖完整。

一次足够大的响应可能超过请求的页长。Bing News、Google News、DuckDuckGo、Wiby 和 SearXNG 的页面长度由服务决定，每次最多保留 100 条有效记录。`extra_retained` 统计超过请求页长而保留的记录，`omitted` 统计超过处理上限的有效记录，`dropped` 统计无法使用的记录。Wikidata 和 Wikipedia 外链续页依赖服务提供的翻页位置。旧版记录中没有这个位置时会显示 `missing_cursor`，请在新目录中重新检索。遇到重复位置会显示 `repeated_cursor` 并停止循环。

- SearXNG 不接收本工具的页长参数。结果非空时，程序会在现有额度内继续查下一页。仍有线索时查看 `capped_jobs`。同一语言、同一检索词的 `rank` 按已保留的顺序累加，跨页不重复编号。旧版短页可直接用 `search --resume` 续查。
- Wikipedia 和 Wikinews 分别使用 `gsroffset`、`sroffset`。任务的 `requested_cursor` 记录本页所用位置，`cursor` 指向下一页。摘要或翻译字段的翻页标记不会触发额外的搜索页。无法使用或未向前推进的位置会产生 `invalid_continuation`，下一页标为 `missing_cursor`。旧版只记录了还有下一页时，程序沿用原先的页长估算并提示 `estimated_offset`。
- 维基系列来源逐条检查记录。整页结构损坏或没有任何可用记录且存在坏行时保留错误状态。合法空页仍显示 `empty`。
- 重新发现站点地图会保留 `robots.txt` 声明里的路径编码。例如 `%2F` 与普通斜杠可指向不同文件。旧记录中缺失的原始路径需要重新发现。被拒绝的跨站地图声明无法排除另一个已选站点独立提供的文章。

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

## 首轮结果里的额外线索

`leads RUN --json` 和 MCP 工具 `search_leads` 在保存的记录内查找候选。用 `--kind identifier`、`--kind date` 或 `--kind quantity` 缩小范围。用 `--status new` 找尚未列入追查计划的词。按照 `next_offset` 翻页，同一记录重复出现的同一线索计一次。

- 编号限于大写字母、连字符或下划线、数字和可选的结尾大写字母。例如 `CE-6`。日期必须有年份。量值需要带支持的单位，数字最多八位。不能自动识别的写法仍可用 `mentions` 直接查询。
- 线索和主题、别名或去掉日期等细节后的主题需要出现在同一条记录。标题、摘要和摘录参与识别。来源名称、网址、网页发布日期、未打开链接的说明不会作为正文。线索按类型轮换，类型内优先展示涉及较多不同主机的线索。不同主机不一定是独立来源。
- `deep` 首轮最多选 3 个词，`exhaustive` 最多选 6 个词。每个词最多追加两项计划，第一项为主题加引号内的标准写法。多来源或 `exhaustive` 模式可以按语言追加第二种写法，例如 `2024年6月25日` 或 `6,5 m/s`。跨语言时只用你已提供的主题和别名。两个请求合用同一预算，部分完成时标为 `partial`。首次主题和手工别名的第一页才会触发自动追查。后续页、导入的记录和摘录仅供离线核对。每次请求共用预算、截止时间、暂停规则与检查点。名称与来源的组合多于剩余预算时，在第一轮里最多预留三分之一预算，优先查询手工指定且未找到的细节、网站和时间范围，再轮到自动线索。没有候选时继续原查询。快速模式、`--no-expand` 或 MCP 的 `expand: false` 关闭自动追查。
- `new` 表示还没计划，`pending` 表示尚无已完成的追查，`partial` 表示部分完成，`checked` 表示所有计划的追查已得到响应，包括空结果。状态只反映请求是否完成。用 `new_matching_urls` 查看该追查实际带回且其他非线索查询没有返回的匹配网址数。多个追查可能指向同一网址。
- `queries` 列出该词的计划写法，未安排查询时列出一个建议词。`hits.jsonl` 里的 `lead_evidence` 按词列出命中字段。`example` 指回一条原始记录及其字段。请核对整段和原网页。每条记录最多索引 64 个不同候选，每份报告最多保留 2,000 个不同候选。超过上限的记录数和未纳入索引的出现次数分别写入 `limits.truncated_observations`、`limits.omitted_occurrences`，并标记 `lead_limit`。原始命中保留在 `hits.jsonl`。
