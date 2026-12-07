# Squishy Studio server entry point for Windows (CPU ToyBackend / local dev).
# Finds the project root relative to this script; holds no absolute paths.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_server.ps1 `
#       [--port N] [--pace wall|free|step] [--test-commands] [--allow-no-origin] `
#       [--seed N] [--client-dir PATH] [--position-encoding f32|u16]

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (Test-Path $VenvPython) {
    $Python = $VenvPython
} else {
    $Python = "python"
}

Push-Location $ProjectRoot
try {
    & $Python -m server @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
