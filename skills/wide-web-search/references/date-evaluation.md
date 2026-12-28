# 日期检索能补到什么

讨论日食时，“4 月 8 日发生”和“4 月 8 日发表”是两个问题。要找事件日期，用 `--detail` 或 `mentions` 查内容。要找特定时间发布的材料，先查来源日期，再检查原始记录写明的时间。两项可以同时使用。

## 来源实际使用的字段

| 来源 ID | 查询字段 | 精度和含义 |
| --- | --- | --- |
| `crossref` | `pub-date` | 按出版日期筛选。记录可能只给年份或月份 |
| `openalex` | `publication_date` | 按出版日期筛选，共享匿名额度可能耗尽 |
| `datacite` | `publicationYear` | 出版年份。一个月的需求会扩到整年 |
| `openlibrary` | `first_publish_year` | 初版年份，可能与手中的版本不同 |
| `arxiv` | `submittedDate` | 首次提交日期，须同时给出起止日。期刊发表日期需另查 |
| `archive` | `date` | Internet Archive 条目的目录日期，依资料类型而异 |
| `hn` | `created_at_i` | Hacker News 社区发帖时间，同一文章可多次提交 |
| `stackoverflow` | `creation_date` | 提问时间。创建问题后可能继续更新 |

使用 `sources --json` 查看来源能力，`plan --json` 查看这次实际采用的字段、范围及 `without_native_filter`。不支持上述字段的服务仍可提供普通结果。网页和部分新闻检索还会尝试时间提示词，索引可能忽略它们。

### 划分时间

- `since` 和 `until` 使用 `YYYY-MM-DD`，包含两端。按时间戳检索的两个社区来源使用 UTC 日界，1970 年以前的范围无法查询。按年份筛选时，会合并相同的年份请求。
- `auto` 安排整个时段。两端齐全、允许扩词时，`deep` 可额外安排最多 4 段，`exhaustive` 最多 8 段。从日、周、月、季度、年依次选择能完整分割且段数符合上限的最细粒度。太长则只请求整段。
- `range` 只安排整段。手工指定 `day`、`week`、`month`、`quarter` 或 `year` 会直接分段，要求两端齐全，最多 36 段。周一至周日为一周，季度从 1、4、7、10 月开始。首尾按给定日期裁剪。
- 程序先安排普通名称检索。分段请求尽量错开来源和名称，先看两端再查中间，减少小额度全用在前几天的情况。执行顺序受限流、等待时间和失败影响。`windows` 按时间显示，续搜会复用已完成的任务。
- `off` 只关闭来源原生日期检索。已保存的旧版报告仍可读取。需要补发联网请求时，使用原始搜索目录和 `search --resume`。要修改日期范围或分段方式，请用新目录。

## 自己复核

以下命令在解压的 Skill 目录内运行。前四条只用虚构数据。最后两条会读取已保存的报告，不发送任何查询。

~~~sh
python scripts/search.py demo --calendar --out research/calendar
python scripts/search.py windows research/calendar --top 2 --json
python scripts/search.py inspect research/calendar --window D3 --window-only --publication inside --json
python scripts/search.py mentions research/calendar "HF-27" --window-change new_evidence --json
python scripts/search.py verify research/calendar --json
python scripts/evaluate_dates.py research/calendar --json
~~~

`evaluate_dates.py` 先校验 `audit.json` 和 `hits.jsonl`，再根据同一批响应计算三组结果。`ordinary` 为没有原生日期筛选的任务，`native` 为额外的日期任务，`union` 为两者并集。导入和后续网页阅读不参与。日期范围不同的多轮报告请在各原始目录中分别测量。

| 列名 | 读法 |
| --- | --- |
| `urls` | 规范化后不同网址数 |
| `with_inside_date` | 有至少一条记录的发表或初版日期落在原始范围内。冲突另见 `with_inside_and_outside` |
| `with_name_in_text` | 有至少一条记录的标题、摘要或摘录出现原检索词或明确提供的别名。查询词字段不计入 |
| `with_inside_date_and_name` | 至少有一条记录同时满足上述日期与名称条件。只能说明文字和日期匹配 |
| `additional_urls` | 仅在原生日期任务中出现的网址 |
| `known_urls_with_different_records` | 其他检索已有的网址中，日期任务提供不同文字或元数据的网址数 |
| `unresolved` / `capped` | 失败或未执行的任务数，以及仍提示后续页或结果上限的任务数 |

`overall` 在所有来源之间去重。`by_source` 在各来源内部比较，因此逐项相加可能重复。`last_run_attempts` 只统计最近一次执行，已复用的任务见 `cached`。

## 公开查询实测

2026 年 12 月 28 日，用五个公开主题核对上述脚本。每行只比较该主题留存的响应。表中“普通 → 合计”分别指不含原生日期检索的结果和加入日期检索后的并集。名称与日期必须在同一条记录里同时命中。

| 检索主题与时段 | 普通网址 | 补到网址 | 合计网址 | 发表日期在范围内，普通 → 合计 | 名称与日期同时匹配，普通 → 合计 | 达到上限的任务 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `solar eclipse`，2024 年 4 月 7 至 9 日 | 30 | 83 | 113 | 0 → 30 | 0 → 1 | 10 |
| 嫦娥六号和 `Chang'e-6`，2024 年 | 62 | 38 | 100 | 3 → 34 | 2 → 8 | 10 |
| はやぶさ2 和 `Hayabusa2`，2020 年 | 46 | 36 | 82 | 1 → 37 | 1 → 20 | 7 |
| `énergie solaire`，2023 年 | 30 | 49 | 79 | 1 → 50 | 1 → 6 | 7 |
| `James Webb Space Telescope`，2024 年 | 99 | 64 | 163 | 8 → 33 | 6 → 25 | 7 |

这些数字也显示了误判风险。

- 日食样本新增了 83 个网址，但只有 1 个网址的记录同时出现目标短语和范围内的发表日期。许多来源只提供目录或社区日期，另一些条目的文字没有完整检索词。判断是否相关仍需阅读来源。
- 法语样本有 8 条记录只精确到较粗的时间范围，无法确认落在所查季度内。它们仍可确定属于 2023 年。`window_match` 与 `time_match` 因此可以不同。
- 韦伯望远镜的额外检索还给 1 个旧网址补了 2 条不同的社区记录。标题、发帖人和日期有差异。这些差异不能证明目标网页被修改。
- 初次执行时，隼鸟二号有 5 项未完成，法语样本有 5 项等待服务冷却。等待后仅续搜原计划的缺口，最后这五组的 `unresolved` 均为 0。隼鸟二号有 10 条 DataCite 记录因整页响应过大而只取了元数据。表中仍列出达到上限的任务。

日期检索需要额外请求。为检查固定额度的取舍，另用已保存的 Crossref 与 Open Library 同一批响应，离线回放 2024 年韦伯望远镜查询。只查普通页时，4 次请求得到 48 个网址，其中 8 个有范围内的发表或初版日期。改为普通首页加日期首页，同样 4 次请求得到 41 个网址，其中 21 个有范围内日期。再续搜 3 次后共 73 个网址，保留原先全部 48 个网址，其中有范围内日期的合计 33 个。这个案例中，有限额度下更聚焦日期也减少了取得的不同网址。

### 怎样复现

下面这组命令会向公开检索服务发送检索词。首次执行建议先运行 `plan` 检查。服务有自己的额度和索引更新周期，结果会随查询时间和网络条件变化。

~~~sh
python scripts/search.py search "solar eclipse" --sources crossref,archive,hn --since 2024-04-07 --until 2024-04-09 --date-windows day --no-expand --mode quick --pages 1 --budget 32 --out research/eclipse
python scripts/search.py search "嫦娥六号" --alias "Chang'e-6" --languages zh,en --sources crossref,datacite,openlibrary,archive --since 2024-01-01 --until 2024-12-31 --date-windows range --mode quick --no-expand --budget 32 --out research/ce6
python scripts/search.py search "はやぶさ2" --alias Hayabusa2 --languages ja,en --sources crossref,datacite,openlibrary --since 2020-01-01 --until 2020-12-31 --date-windows range --mode quick --no-expand --budget 32 --out research/hayabusa
python scripts/search.py search "énergie solaire" --languages fr --sources crossref,datacite,openlibrary --since 2023-01-01 --until 2023-12-31 --date-windows quarter --mode quick --no-expand --budget 32 --out research/solar
python scripts/search.py search "James Webb Space Telescope" --sources crossref,openlibrary,archive,hn,stackoverflow --since 2024-01-01 --until 2024-12-31 --no-expand --pages 2 --page-size 12 --budget 10 --out research/webb
python scripts/search.py search --resume research/webb --budget 7
python scripts/evaluate_dates.py research/webb --json
~~~

对其他四个目录也可运行最后一条命令。不同服务可能以非常宽泛的方式匹配关键词。全文未收录、语言变体、搜索排序、目录日期错误和访问限制都可能影响结果。命中数无法换算为全网召回率。

## English summary

Use `--since` or `--until` for inclusive bounds. Crossref and OpenAlex filter on publication dates. DataCite and Open Library use publication and first-publication years. arXiv uses submission dates and requires both bounds. Internet Archive searches catalog dates. Hacker News and Stack Overflow search submission and question dates using UTC. Each provider can interpret or ignore bounds, so compare `window_match` with `time_match` and check the source.

Use `python scripts/evaluate_dates.py RUN --json` from the extracted skill. The script verifies the saved core files, excludes later imports and page reads, and compares ordinary and native date queries from the same run. The table reports unique URLs, additional URLs, URLs with in-range publication metadata, simultaneous date and name matches, and outstanding pages. A name match needs the topic or a supplied alias in the same observation. The counts describe recorded results. They cannot establish relevance, source independence, a fixed-budget benefit or total web coverage.
