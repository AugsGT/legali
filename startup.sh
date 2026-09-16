#!/bin/bash
# Starts the API, which also serves the web page.
cd "$(dirname "$0")"
source .venv/bin/activate
echo "Open http://localhost:8000/pages/index.html"
uvicorn backend.app.api:app --host 127.0.0.1 --port 8000
