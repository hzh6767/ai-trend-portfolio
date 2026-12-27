# Agent Trace Analyzer

A dependency-free analyzer for JSONL traces from LLM agents. It computes latency percentiles, error rate, trace and tool-call counts, and a per-tool breakdown so agentic workflows can be reviewed before deployment.

Each record should include `trace_id`, `event`, `started_at_ms`, `ended_at_ms`, and optional `status` / `tool`. Timestamps use finite numeric milliseconds. The CLI streams JSONL records and retains durations for the final sort. Percentiles use linear interpolation at `(n - 1) × p`. Missing or null trace IDs do not add a distinct trace.

```powershell
python -m agent_trace_analyzer --input traces.jsonl
```

## Development

```powershell
python -m unittest discover -s tests -v
```
