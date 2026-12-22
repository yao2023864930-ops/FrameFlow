param(
    [int]$Count = 2000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"

& $python (Join-Path $PSScriptRoot "benchmark_scan.py") --count $Count
