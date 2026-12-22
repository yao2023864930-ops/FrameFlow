param(
    [switch]$Clean,
    [string]$DistPath = "dist"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "Create the virtual environment first: python -m venv .venv"
}

& $python -B scripts\windows_resources.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$pyiArgs = @("-m", "PyInstaller", "--noconfirm", "--distpath", $DistPath)
if ($Clean) { $pyiArgs += "--clean" }
$pyiArgs += "scripts\frameflow-windows.spec"
& $python @pyiArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Built: $DistPath\FrameFlow\FrameFlow.exe"
