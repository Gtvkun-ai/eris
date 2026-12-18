@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5188/health' -TimeoutSec 1; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
    start "" msedge --app=http://127.0.0.1:5188/ --window-size=1080,820 --window-position=48,54
) else (
    ".venv\Scripts\python.exe" "tools\interactive_stage\server.py" --standalone --study --open
)
