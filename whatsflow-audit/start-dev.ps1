<#
One-command local development launcher for WhatsFlow Audit (Django Backend + React Frontend).
[Part: Local Full-Stack Development Launcher]
#>

# Resolve backend directory path relative to this script's location.
$backendDir = Join-Path $PSScriptRoot "backend"
# Resolve frontend directory path relative to this script's location.
$frontendDir = Join-Path $PSScriptRoot "frontend"

# Open a dedicated PowerShell window running Django + eager Celery on http://127.0.0.1:8000.
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$backendDir'; `$env:CELERY_TASK_ALWAYS_EAGER='true'; uv run python manage.py runserver"

# Open a second dedicated PowerShell window running React Vite on http://localhost:5173.
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$frontendDir'; npm run dev"
