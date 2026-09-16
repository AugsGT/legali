# Starts the API, which also serves the web page.
Set-Location $PSScriptRoot
Write-Host "Open http://localhost:8000/pages/index.html"
.venv\Scripts\python.exe -m uvicorn backend.app.api:app --host 127.0.0.1 --port 8000
