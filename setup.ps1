# Setup on Windows. Needs uv (https://docs.astral.sh/uv/). Safe to run again.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Stops the script when a program reports failure
function Invoke-Step($Program) {
    & $Program @args
    if ($LASTEXITCODE -ne 0) { throw "Step failed: $Program $args" }
}

if (-not (Test-Path .venv)) { Invoke-Step uv venv .venv --python 3.12 }
$python = ".venv\Scripts\python.exe"

# The graphics card build of PyTorch if there is an NVIDIA card
$torchIndex = "https://download.pytorch.org/whl/cpu"
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $torchIndex = "https://download.pytorch.org/whl/cu128"
}
Invoke-Step uv pip install --python $python "torch==2.11.0" --index-url $torchIndex
Invoke-Step uv pip install --python $python -c backend\requirements.lock `
    -r backend\requirements.txt -r training\requirements.txt `
    -r backend\requirements-test.txt

# The settings must exist before the index is built, because they name its model
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
Invoke-Step $python backend\scripts\ingest.py --if-missing

& $python backend\scripts\check_setup.py
if ($LASTEXITCODE -eq 0) {
    Write-Host "Setup complete. Run .\start.ps1"
} else {
    Write-Host "Fix the lines marked MISSING (edit .env if needed), then run this again."
}
