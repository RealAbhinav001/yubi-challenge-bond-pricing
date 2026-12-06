# Windows one-command runner (no make required).
#   .\run.ps1            -> build container, price sample book, serve dashboard on http://localhost:8000
#   .\run.ps1 -Local     -> same, without Docker (uses .venv)
#   .\run.ps1 -Test      -> run the test suite locally
param([switch]$Local, [switch]$Test)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if ($Local -or $Test) {
    if (-not (Test-Path .venv)) {
        python -m venv .venv
        .\.venv\Scripts\pip install --no-deps -r requirements.lock
    }
    $env:PYTHONPATH = "src"
    if ($Test) { .\.venv\Scripts\python -m pytest; exit $LASTEXITCODE }
    .\.venv\Scripts\python -m bondengine demo
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    .\.venv\Scripts\python -m bondengine serve
} else {
    docker build --target runtime -t meridian:1.0.0 .
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    docker run --rm -p 8000:8000 meridian:1.0.0
}
