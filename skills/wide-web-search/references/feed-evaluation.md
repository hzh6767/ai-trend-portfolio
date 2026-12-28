# 订阅补查能找回哪些内容

搜索引擎可能还没索引新公告。指定可信发布方后，`feeds` 可以检查官网列出的订阅源。它只处理这次实际返回的条目。旧文章可能已滚出订阅，站点也可能只有新闻栏目或脚本生成的列表。

## 先用离线示例验证

从解压后的 Skill 目录执行下列命令。示例全部是虚构的。选择空的输出目录。

~~~sh
python scripts/search.py demo --feeds --out feed-demo
python scripts/search.py feed-items feed-demo --status unretained
python scripts/search.py inspect feed-demo --feed "F1#2"
python scripts/search.py mentions feed-demo "7.2 m/s" --feed "F1#2"
python scripts/evaluate_feeds.py feed-demo --labels examples/feed-labels.json --json
~~~

两份订阅共 11 条。示例标签把与观测站有关的 6 条列为相关，另外 5 条列为无关。6 条都命中，但只有 5 条能进入网址列表。`F1#4` 没有网址，仍能在订阅条目中找到。`F1#1` 和 `F1#2` 共用一个网址，却有不同读数。对照时请用条目编号核实，避免把首报和更正拼成同一次观测。`F1#3` 只在推荐区提到观测站。`F2#1` 的关键词出现在正文第 300 个字符之后。

## 公开样本

2026 年 12 月 28 日（UTC）用一份已保存的“月球探测”报告做了对照。先通过 `www.nasa.gov` 和 `global.jaxa.jp` 的首页确定同主机订阅地址，再对三份固定的订阅文件用 `月球`、`Moon`、`lunar` 补查。以下数字按原始文件的 SHA-256 前 12 位标记。

| 订阅 | 摘要前缀 | 条目 | 正文或标题命中 | 仅推荐区命中 |
| --- | --- | ---: | ---: | ---: |
| [NASA](https://www.nasa.gov/feed/) | `955883288694` | 10 | 1 | 1 |
| [JAXA 更新](https://global.jaxa.jp/rss/new.rdf) | `d114e8d52f46` | 0 | 0 | 0 |
| [JAXA 公告](https://global.jaxa.jp/rss/press.rdf) | `40a0abb890ef` | 20 | 1 | 0 |

合并后的网址数从 710 增至 712，原始记录从 784 增至 786。新增的两条分别涉及 MoonFall 和 SLIM。前者保存了正文片段，后者只有标题可用。JAXA 的 8 个描述字段包含跳转代码，已排除。NASA 的一篇火星车文章仅在相关阅读里提到月球，保留了推荐线索，没有把该文算作直接命中。原有 12 个未解决的检索任务仍在报告中。

按这 30 条标题与地球的月球探测是否相关做一次人工对照，归入相关的两条都命中，其余 28 条未直接命中。该小样本用于检查误收推荐链接的修复，同一批材料也用于开发。它无法代表其他主题或整个互联网的召回率。线上订阅持续更新，重新获取时可能变动。

同日还尝试了四个中文官网。`www.cnsa.gov.cn` 请求超时，`www.cas.cn` 域名解析失败，`www.gov.cn` 和 `www.news.cn` 的首页没有找到符合条件的入口。四项都未提供订阅记录。首页缺少可识别入口时，仍需查阅新闻栏目、官网检索或其他公开资料。

## 对照自己的研究

~~~sh
python scripts/search.py feeds ORIGINAL --publisher www.nasa.gov --publisher global.jaxa.jp --term 月球 --term Moon --term lunar --out supplemented
python scripts/search.py feed-items supplemented --status related_only --json
python scripts/evaluate_feeds.py supplemented --json
~~~

`ORIGINAL` 要换成已有报告目录。若有原始订阅文件，也可以改用多次 `--file`，整个过程离线运行。评测脚本随 Skill ZIP 分发，要求报告有可通过校验的清单。它按规范化网址重新计算基线和增量，并与程序生成的统计对照。

- `baseline_urls` 包含报告中所有非订阅记录。合并多轮搜索后，原本的新增网址可能已被另一轮覆盖。
- `additional_with_term_match` 只计相关字段命中的新增网址。`additional_without_term_match` 可用于检查 `--all-entries` 引入的额外条目。
- `partial_text` 表示记录仅保存了部分文字。`unread_content` 表示外部或暂不支持的 Atom 正文没有读到。`unexamined` 和 `more_pages` 分别反映条目上限及后续页提示。
- `updated_urls` 统计已有网址上的不同记录。发布者名称、标题、日期或摘要不同都可能造成差异，不能据此断言正文已修订。

给已检查条目标注相关性时，参照 [示例标签](../examples/feed-labels.json) 准备自己的 JSON 文件。`relevant` 和 `irrelevant` 用 `F1#2` 或 `R2/F1#2` 标识位置。未标条目不参与评分。可以选填 `sha256`，从评测输出的 `source_digests` 复制对应值，防止条目换序后误用标签。`term_match` 衡量直接匹配，`retained` 衡量实际进入结果的记录，分母为零时对应指标为 `null`。
