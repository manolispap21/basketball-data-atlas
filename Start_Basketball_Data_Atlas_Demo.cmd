@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. See docs\GETTING_STARTED.md.
    pause
    exit /b 1
)

title Basketball Data Atlas - Synthetic Demo

if not exist "demo_data\demo_manifest.json" (
    ".venv\Scripts\python.exe" -m scripts.demo.generate
    if errorlevel 1 (
        echo Demo generation failed. See docs\DEMO.md. Existing data was not overwritten.
        pause
        exit /b 1
    )
)

start "" /min powershell.exe -NoProfile -Command "$deadline=(Get-Date).AddSeconds(90); do { try { $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8051/healthz' -TimeoutSec 2; if ($r.StatusCode -eq 200 -and ($r.Content | ConvertFrom-Json).service -eq 'basketball-data-atlas') { Start-Process 'http://127.0.0.1:8051/'; exit } } catch {}; Start-Sleep -Seconds 1 } while ((Get-Date) -lt $deadline)"

".venv\Scripts\python.exe" -m dashboard --data-dir demo_data --port 8051

if errorlevel 1 pause
