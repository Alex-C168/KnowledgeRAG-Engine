# Start the FastAPI development server from the project root.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
