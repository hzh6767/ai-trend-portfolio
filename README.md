# AI Trend Portfolio

Ten small, auditable AI engineering projects focused on the production trends that matter now: agent reliability, RAG evaluation, prompt-injection defense, structured outputs, model routing, cost observability, trace analysis, privacy, semantic caching, drift monitoring, and tool contracts.

The ten projects below are self-contained offline CLIs with unit tests and a Python standard-library runtime. They require no API keys.

## Wide Web Search · AI 多源检索

[使用说明](skills/wide-web-search) · [Agent Skill](skills/wide-web-search/SKILL.md) · [Downloads](skills/wide-web-search/references/releases.md) · [English guide](skills/wide-web-search/README.en.md)

**[Wide Web Search](skills/wide-web-search)** is a standalone agent skill, command-line research tool and local MCP server. It searches multilingual aliases, tracks candidate websites, and follows new identifiers, dates and measurements within the same budget. Use calendar windows to revisit specific dates and compare what they add to ordinary results. Check RSS, Atom and JSON Feed snapshots for announcements and corrections. Compare feeds, list pages and publisher sitemaps. Track which search terms and original positions survive the file and link limits. Resume outstanding same-host files or inspect supplied snapshots offline. Inspect skipped entries and related links separately. Combine saved searches offline to see the URLs and evidence each round added, trace every observation to its source and review remaining gaps. Public searches submit terms to selected providers. The demo and test suite stay offline.

~~~sh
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
python skills/wide-web-search/scripts/search.py search "月球探测" --alias "lunar exploration" --detail 月球背面 --out research/moon
~~~

Open `research/moon/report.html` to review the results, source coverage and follow-up queries.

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
