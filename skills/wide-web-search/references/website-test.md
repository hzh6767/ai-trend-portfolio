# 多语种官网查找测试

这个测试衡量给定一个明确的对象名时，程序能否在结果里找到一个预先选定的域名。它不衡量全文覆盖率、每个候选网址的相关性、链接是否继续可用或内容是否可信。

## 方法

先用另一组 12 个问题开发候选官网功能，再固定 [24 个不同的测试对象](../examples/website-targets.json)，每种语言 4 个。名单中有博物馆、政府机构、大学和公共交通机构，都是较容易在 Wikidata 查到的对象。不能据此推测小众个人网站、突发新闻或没有 Wikidata 条目的对象会有相同表现。

每题使用 `quick`、1 页、每次请求 10 条、最多 9 次请求。服务选用 Wikipedia、Wikipedia 外链、Wikidata、Wikinews、Hacker News 和 Wiby。两列来自同一组抓取记录。对照列移除 P856 记录后重新合并排序，保留实体搜索。实验列保留候选官网记录并使用其排序信号。两列之间的差异包含了额外请求和排序调整的共同影响。目标域名只参与最后的计分。

把每个目标域名或其子域名第一次出现的位置记为名次。未命中时该题的倒数名次记为零。平均倒数名次越高，代表目标通常越靠前。

## 2026 年 12 月 27 日的记录

这一轮总共发起 192 次请求，其中 48 次用于查询网站属性。每个来源均返回了可解析的响应。某些响应没有结果。数据采集后完善了定长订阅的保留逻辑等功能，再用存下的相同记录进行离线评分。重新在线采集可能得到不同数量的结果。

| 指标 | 移除候选官网 | 保留候选官网 |
| --- | ---: | ---: |
| 目标域名出现 | 20 / 24 | 24 / 24 |
| 进入前 5 条 | 4 / 24 | 24 / 24 |
| 进入前 10 条 | 5 / 24 | 24 / 24 |
| 平均倒数名次 | 0.1041 | 0.6667 |

| 查询词 | 预设域名 | 移除后名次 | 保留后名次 |
| --- | --- | ---: | ---: |
| International Energy Agency | `iea.org` | 6 | 2 |
| Smithsonian Institution | `si.edu` | 4 | 2 |
| Blender Foundation | `blender.org` | 2 | 2 |
| New Zealand Parliament | `parliament.nz` | 29 | 2 |
| 中国国家博物馆 | `chnmuseum.cn` | 未找到 | 2 |
| 复旦大学 | `fudan.edu.cn` | 未找到 | 2 |
| 香港天文台 | `hko.gov.hk` | 未找到 | 2 |
| 台北101 | `taipei-101.com.tw` | 21 | 2 |
| 東京国立博物館 | `tnm.jp` | 18 | 2 |
| 京都大学 | `kyoto-u.ac.jp` | 12 | 2 |
| 気象庁 | `jma.go.jp` | 23 | 1 |
| 横浜市 | `yokohama.lg.jp` | 27 | 1 |
| Bibliothèque nationale de France | `bnf.fr` | 22 | 1 |
| Musée d'Orsay | `musee-orsay.fr` | 2 | 2 |
| Université de Montréal | `umontreal.ca` | 30 | 2 |
| Agence spatiale canadienne | `asc-csa.gc.ca` | 15 | 1 |
| Biblioteca Nacional de España | `bne.es` | 未找到 | 2 |
| Universidad Nacional Autónoma de México | `unam.mx` | 21 | 2 |
| Museo del Prado | `museodelprado.es` | 11 | 1 |
| Universidad de Buenos Aires | `uba.ar` | 4 | 2 |
| Deutsche Nationalbibliothek | `dnb.de` | 18 | 1 |
| Technische Universität München | `tum.de` | 21 | 2 |
| Deutscher Wetterdienst | `dwd.de` | 19 | 1 |
| Schweizerische Bundesbahnen | `sbb.ch` | 11 | 1 |

## 在本地复测

第一条命令会把公开测试词发送至上述服务，每题最多 9 次请求，24 题共计最多 216 次。同一服务设置了至少 4 秒的请求间隔。服务限流、网络错误与抓取时间会影响结果。第二条命令只对本地收集记录重新评分。

~~~sh
python scripts/evaluate_websites.py --runs research/website-check --fetch
python scripts/evaluate_websites.py --runs research/website-check
~~~

使用 `--targets path/to/targets.json` 可以替换名单。格式为数组，每行包括语言代码、公开检索词和预期域名。每份清单使用独立目录。报告会保留每题的错误和未完成任务数，判断结果时请一起查看。
