# AI Cost Observer

Offline cost and budget analysis for LLM request logs. It prefers explicit token counts and otherwise estimates one token per four characters. It applies a sample price table in USD per million tokens. Check your current rates before budgeting. It accepts JSON Lines so it can be used in CI, cron jobs, or a gateway log pipeline.

```powershell
python -m ai_cost_observer --input examples.jsonl --budget 1.00
```

Records are read one line at a time. Decimal totals are compared before display rounding. With a budget, `first_over_budget_call` gives the first one-based call index that exceeds it, or `null` if none do. Exit codes are 0 for success, 2 for invalid data and 3 for exceeding the budget.

## Development

```powershell
python -m unittest discover -s tests -v
```
