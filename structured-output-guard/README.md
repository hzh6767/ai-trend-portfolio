# Structured Output Guard

Schema-first validation for JSON returned by LLMs. It extracts fenced JSON, rejects malformed or ambiguous output, and validates a small auditable JSON Schema subset without an API key.

```powershell
python -m structured_output_guard --schema schema.json --response response.txt
```

Supported keywords are `type`, `required`, `properties`, `items`, `enum`, and `additionalProperties`. `additionalProperties` takes a boolean. Object keywords and `items` imply the matching container when `type` is absent. Unsupported constraints and malformed subschemas are rejected even for absent fields or empty arrays. Both files are checked for duplicate keys and non-finite numbers. A failed check returns JSON and exit code 2.

## Development

```powershell
python -m unittest discover -s tests -v
```
