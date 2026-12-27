param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
& $Python (Join-Path $PSScriptRoot "run_all_checks.py")
if ($LASTEXITCODE -ne 0) {
    throw "Portfolio checks failed with exit code $LASTEXITCODE"
}
