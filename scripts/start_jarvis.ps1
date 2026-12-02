$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Virtual environment not found. Follow README.md installation first." -ForegroundColor Yellow
    exit 1
}
& ".venv\Scripts\python.exe" "main.py"
