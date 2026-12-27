# Tool Contract Checker

`tool-contract-checker` validates a small JSON-compatible tool contract before an agent is allowed to invoke it. It checks required and unknown parameters, primitive types, enums and bounds, then reports high-signal safety warnings for path traversal and shell-like argument values. It is deterministic and stdlib-only.

```powershell
python -m tool_contract_checker --demo
python -m tool_contract_checker --contract contract.json --arguments-file arguments.json
python -m unittest discover -s tests -v
```

Example `contract.json`

```json
{
  "name": "list_reports",
  "parameters": {"limit": {"type": "integer", "minimum": 1}},
  "required": ["limit"],
  "allow_extra": false
}
```

Use `{"limit": 10}` in `arguments.json` or pass it inline with `--arguments`. The CLI reports JSON and exits with 0 on success and 2 on invalid input or a contract violation. Warnings are advisory. Supported parameter constraints are `type`, `enum`, `minimum` and `minLength`. Arrays and objects are checked at the container level.

The checker does not execute tools. Treat its result as a gate before dispatching to a real tool runner, and keep the contract as the single source of truth for the tool's argument shape.
