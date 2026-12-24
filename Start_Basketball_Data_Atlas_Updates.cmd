@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    pause
    exit /b 1
)

title Basketball Data Atlas

start "" /min powershell.exe -NoProfile -Command "$deadline=(Get-Date).AddSeconds(90); do { try { $r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8050/healthz' -TimeoutSec 2; if ($r.StatusCode -eq 200 -and ($r.Content | ConvertFrom-Json).service -eq 'basketball-data-atlas') { Start-Process 'http://127.0.0.1:8050/'; exit } } catch {}; Start-Sleep -Seconds 1 } while ((Get-Date) -lt $deadline)"

".venv\Scripts\python.exe" -m dashboard --enable-updates

if errorlevel 1 pause
