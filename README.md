# AI Trend Portfolio

Ten small, auditable AI engineering projects focused on the production trends that matter now: agent reliability, RAG evaluation, prompt-injection defense, structured outputs, model routing, cost observability, trace analysis, privacy, semantic caching, drift monitoring, and tool contracts.

Every project is self-contained, uses the Python standard library at runtime, has a CLI, and includes unit tests. No project requires an API key or makes a network request.

## Projects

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

PowerShell users can select an interpreter with `./run_all_checks.ps1 -Python python`. The runner executes each unit suite, compiles the source and tests, then checks all ten CLIs with disposable offline examples. It verifies both the output and expected exit code, including the scanner's blocked demo.

## Working with your own data

* [Model drift](08-model-drift-monitor) compares two local data windows with optional thresholds and a CI exit gate.
* [Tool contracts](09-tool-contract-checker) checks JSON arguments and a user-supplied contract without running a tool.
* [Cost](ai-cost-observer) and [trace](agent-trace-analyzer) analysis read JSONL incrementally. Budget comparisons use decimal arithmetic.
* [Structured output](structured-output-guard) rejects ambiguous JSON, unsupported constraints and non-finite numbers.
* [Prompt scanning](prompt-injection-firewall) can omit source text and matched spans from reports.

## Audit Boundary

The projects are intentionally offline and deterministic. Inputs are treated as untrusted data, malformed records fail closed, and the demos do not contact model providers. Use these examples as engineering references. Validate thresholds and prices against the data and providers you actually use.

## License

Each project is released under the MIT License unless its own directory states otherwise.
