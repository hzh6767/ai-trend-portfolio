# Model Drift Monitor

An offline, stdlib-only monitor for detecting changes between a baseline feature distribution and a current window. Numeric features use a fixed-width histogram and population stability index (PSI); categorical features use Jensen-Shannon divergence. Results are deterministic and JSON serializable.

```powershell
python -m model_drift_monitor --demo
python -m unittest discover -s tests -v
```

To check a local report, save the following as `windows.json`.

```json
{
  "baseline": {"latency_ms": [80, 95, 100], "region": ["east", "west"]},
  "current": {"latency_ms": [180, 195, 200], "region": ["west", "west"]},
  "thresholds": {"latency_ms": 0.2, "region": 0.05}
}
```

Run `python -m model_drift_monitor --input windows.json --json --fail-on-drift`. Invalid data returns exit code 2. With the optional gate enabled, detected drift returns 3. Use `--bins` to adjust histogram resolution from the default of 10.
