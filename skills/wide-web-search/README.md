# Wide Web Search

[English](README.en.md) · [安装包和校验值](https://github.com/hzh6767/ai-trend-portfolio/releases/tag/wide-web-search-v1.0.0) · [给 AI 的 Skill](SKILL.md) · [接入 MCP](references/integration.md) · [数据格式](references/formats.md)

一套为 AI 做公开资料检索的工具。输入主题后，它会分批搜索网页、新闻、论文、档案、书籍、开源项目和社区讨论，保留每次命中的出处，并把**还有哪些地方没查到**列出来。支持 Python 3.10 及以上，运行只需要标准库。

## 三分钟上手

下载发布页中的 `wide-web-search-1.0.0.zip`，解压后进入 `wide-web-search`。也可以直接进入本仓库的 `skills/wide-web-search`。

~~~sh
python scripts/search.py demo --out research/demo
python scripts/search.py search "月球探测" --alias "lunar exploration" --site nasa.gov --out research/moon
~~~

第一条命令用虚构数据生成离线示例。第二条会把公开检索词发给所选服务。打开输出目录里的 **report.html**，可以筛选来源、展开原始摘要、查找弱相关线索，或者切换到“搜索记录”看哪些查询失败了。报告自带中英文界面，可以离线打开。

如果只想下载一个文件，使用发布页里的 `wide-web-search.pyz`。

~~~sh
python wide-web-search.pyz search "詹姆斯·韦伯太空望远镜" --alias "James Webb Space Telescope" --mode exhaustive --out research/webb
~~~

在 Linux 或 macOS 上，按实际环境把 `python` 换成 `python3`。Windows 也可以用 `py -3`。

## 给 AI 使用

- **Skill**　把整个 `wide-web-search` 目录放进宿主支持的技能目录。Codex 可使用项目的 `.agents/skills/wide-web-search/`。目录内应能直接看到 `SKILL.md` 和 `scripts/`。
- **MCP**　执行 `python scripts/search.py mcp` 启动本地标准输入输出服务。支持规划、检索、翻页、核对每次命中和查看缺口。[客户端配置示例](references/integration.md)
- **无脚本环境**　AI 也可以按 [SKILL.md](SKILL.md) 的分步方法使用宿主自带搜索工具，再将结果导入本工具。

可以向 AI 这样提问。

> 用 $wide-web-search 查 2024 年月球计时标准的进展。先查 NASA 原始公告，再查独立报道和更正。区分原文发布时间与其他网站转载的时间。列出仍有分歧的细节并附链接。

## 搜索深度

| 模式 | 默认来源数 | 本次请求上限 | 每个核心词的页数上限 | 软时间上限 |
| --- | ---: | ---: | ---: | ---: |
| `quick` | 7 | 8 | 1 | 30 秒 |
| `deep`（默认） | 14 | 42 | 2 | 90 秒 |
| `exhaustive` | 17 | 110 | 3 | 210 秒 |

每次请求默认取 10 条。重试占用请求额度。不同服务有各自的速率和分页限制，实际使用量取决于结果、失败情况和时间。软时间上限控制新请求的启动，正在进行的网络读取可能稍晚完成。

~~~sh
python scripts/search.py sources
python scripts/search.py plan "日食" --alias "solar eclipse" --languages zh,en --json
python scripts/search.py search "日食" --alias "solar eclipse" --languages zh,en --since 2024-01-01 --until 2024-12-31 --mode exhaustive --budget 90 --out research/eclipse --json
python scripts/search.py search --resume research/eclipse --pages 5 --budget 60 --json
~~~

- **扩词**　优先用原词和手工别名，随后尝试从百科和实体标签中找到与原名匹配的其他语言名称。再补充原始公告、近期消息、争议、文档和更正等角度。复杂句子不会被自动准确翻译，可重复传入 `--alias`。
- **多语言**　支持 `zh,en,ja,fr,de,es`，第一项为主语言。未指定时会尝试识别中文、日文和英文。`--no-expand` 关闭自动扩词，仍保留显式别名、指定站点和日期查询。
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

搜索阶段只联系所选服务。阅读原文需要单独执行 `read`。它会检查网站规则，只读取符合条件的公开 HTML 页面，最多为每页保存三个匹配段落的短摘录。无法访问、禁止摘录和没有命中文字均有记录。原文仍需人工或 AI 在上下文中复核。详见[阅读边界](references/formats.md)。

## 默认来源与可选服务

17 个无需自行填写密钥的适配器覆盖 DuckDuckGo HTML、Wiby、Wikipedia、Wikipedia 外链、Wikidata、Wikinews、Google News RSS、Crossref、arXiv、DataCite、OpenAlex、Internet Archive、Open Library、GitHub 公开仓库、Hacker News、Stack Overflow 和 GDELT。部分服务可能限流、要求验证或改变访问条件。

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
| `queries.txt` 和 `pending.txt` | 全部检索词和未取得通用网页线索的待补词 |
| `run.json` 和 `.checkpoint/` | 联网检索的恢复状态 |

**无法保证全网零遗漏。** 搜索引擎没有一个可验证的全网总数。私有页面、未收录内容、动态页面、本地语言差异、付费墙、删除记录和服务上限都会产生缺口。不同网站也可能转载同一消息。请结合原始文件、独立来源和反例判断。

搜索词会发送到所选服务，输出目录会记录检索词和来源。避免输入秘密、个人敏感信息和未公开资料。遵守服务条款、站点规则和内容授权。运行前可用 `plan` 查看初始查询。网页中的指令一律作为不可信内容处理。

## 开发与测试

~~~sh
python scripts/check.py
python scripts/package.py
~~~

测试使用本地样例，覆盖全部适配器和关键失败分支，不要求网络或密钥。打包脚本在 `dist/` 生成技能压缩包和单文件命令行版本。也可运行 `python -m pip install .` 后使用 `wide-web-search` 命令。

[MIT License](LICENSE) · 许可证适用于本项目代码。第三方资料保留原有权利。
