# AI Trend Portfolio

Ten small, auditable AI engineering projects focused on the production trends that matter now: agent reliability, RAG evaluation, prompt-injection defense, structured outputs, model routing, cost observability, trace analysis, privacy, semantic caching, drift monitoring, and tool contracts.

The ten projects below are self-contained offline CLIs with unit tests and a Python standard-library runtime. They require no API keys.

## Wide Web Search · AI 多源检索

[使用说明](skills/wide-web-search) · [Agent Skill](skills/wide-web-search/SKILL.md) · [Downloads](skills/wide-web-search/references/releases.md) · [English guide](skills/wide-web-search/README.en.md)

**[Wide Web Search](skills/wide-web-search)** is a standalone agent skill, command-line research tool and local MCP server. Search public web, news and specialist sources across languages. Follow dates, identifiers and measurements into the original records. The CLI can also check named publishers for missing announcements, links, archived articles and PDF attachments. Compare saved runs, see outstanding work and go directly from a matching term to a passage in its source.

**[扫描件核对示例](skills/wide-web-search/references/releases.md)** · 第 2 页写着 21.75 mm，第 3 页将它更正为 19.50 mm。下载离线对照页即可查看两页原图、可复制文字和识别结果。示例数据为虚构记录。

For mixed text and images, the [local OCR walkthrough](skills/wide-web-search/references/ocr.md) shows how to check the whole page and separate machine readings from searchable text. Two passes can still misread the same decimal point. Check the image before citing a figure.

Try two fictional publisher passes offline.

~~~sh
python skills/wide-web-search/scripts/search.py demo --explore --out research/example
python skills/wide-web-search/scripts/search.py plan --from research/example --publisher example.org --json
python skills/wide-web-search/scripts/search.py verify research/example --json
~~~

Open `research/example/report.html`, choose **English** and select **All passes** in the publisher panel. Compare the excerpts for `HF-27` with the unconfirmed link for `HF-99`.

For a live search, see the [quick start](skills/wide-web-search/README.en.md). Search terms are sent to the selected providers. Use `--publisher` with `explore` only for independently trusted public hosts. The examples below use local data.

~~~sh
python skills/wide-web-search/scripts/search.py demo --pdfs --out research/pdf
python skills/wide-web-search/scripts/search.py pdf-items research/pdf --needs-context --json
python skills/wide-web-search/scripts/evaluate_pdfs.py research/pdf --labels skills/wide-web-search/examples/pdf-labels.json
python skills/wide-web-search/scripts/search.py demo --sitemaps --out research/maps
python skills/wide-web-search/scripts/search.py sitemap-items research/maps --matched-term 风速
python skills/wide-web-search/scripts/search.py demo --headlines --out research/pages
python skills/wide-web-search/scripts/search.py inspect research/pages --publisher-group additional
python skills/wide-web-search/scripts/search.py demo --feeds --out research/feeds
python skills/wide-web-search/scripts/search.py inspect research/feeds --feed "F1#2"
python skills/wide-web-search/scripts/search.py demo --calendar --out research/calendar
python skills/wide-web-search/scripts/search.py windows research/calendar --json
python skills/wide-web-search/scripts/evaluate_dates.py research/calendar
python skills/wide-web-search/scripts/search.py demo --discovery --out research/station
python skills/wide-web-search/scripts/search.py leads research/station --json
python skills/wide-web-search/scripts/search.py demo --update --out research/update
python skills/wide-web-search/scripts/search.py combine research/station research/update --out research/both --json
python skills/wide-web-search/scripts/search.py inspect research/both --batch R2 --change new_evidence --json
python skills/wide-web-search/scripts/search.py verify research/both --json
~~~

## Offline projects

| Project | Focus |
| --- | --- |
| [`rag-eval-kit`](rag-eval-kit) | Offline RAG retrieval, citation, grounding, and token metrics |
| [`prompt-injection-firewall`](prompt-injection-firewall) | Explainable Unicode-aware prompt-injection and exfiltration rules |
| [`llm-router-lab`](llm-router-lab) | Deterministic routing by capability, health, quality, cost, and latency |
| [`structured-output-guard`](structured-output-guard) | Schema-first validation for model-generated JSON |
| [`ai-cost-observer`](ai-cost-observer) | Offline token, price, and budget analysis for JSONL logs |
| [`agent-trace-analyzer`](agent-trace-analyzer) | Agent latency, error, and tool-call observability |
| [`pii-redactor`](pii-redactor) | Explainable offline redaction for prompts and traces |
| [`07-semantic-cache-sim`](07-semantic-cache-sim) | Deterministic similarity-cache behavior and hit/miss analysis |
| [`08-model-drift-monitor`](08-model-drift-monitor) | Baseline-versus-current quality and latency drift detection |
| [`09-tool-contract-checker`](09-tool-contract-checker) | Validation of tool schemas, arguments, and result contracts |

## Run Everything

Use Python 3.10 or newer on Linux, macOS or Windows. The runner uses the selected interpreter and the local source for each project. No installation step is needed.

```sh
python run_all_checks.py
```

PowerShell users can select an interpreter with `./run_all_checks.ps1 -Python python`. The runner executes each unit suite, compiles the source and tests, then checks all ten CLIs with disposable offline examples. It verifies both the output and expected exit code, including the scanner's blocked demo. It also runs the search skill's offline tests and synthetic example.

## Working with your own data

* [Model drift](08-model-drift-monitor) compares two local data windows with optional thresholds and a CI exit gate.
* [Tool contracts](09-tool-contract-checker) checks JSON arguments and a user-supplied contract without running a tool.
* [Cost](ai-cost-observer) and [trace](agent-trace-analyzer) analysis read JSONL incrementally. Budget comparisons use decimal arithmetic.
* [Structured output](structured-output-guard) rejects ambiguous JSON, unsupported constraints and non-finite numbers.
* [Prompt scanning](prompt-injection-firewall) can omit source text and matched spans from reports.

## Audit Boundary

The ten offline projects and their test fixtures are deterministic. Inputs are treated as untrusted data, malformed records fail closed, and the demos do not contact model providers. Use these examples as engineering references. Validate thresholds and prices against the data and providers you actually use. The optional search skill has its own [data and access boundaries](skills/wide-web-search/references/formats.md).

## License

Each project is released under the MIT License unless its own directory states otherwise.
