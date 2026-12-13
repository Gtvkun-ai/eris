@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHON=%~dp0python\python.exe"
if not exist "%PYTHON%" set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
set "ERIS_PROJECT_ROOT=%~dp0"
set "HF_HOME=%~dp0.cache\huggingface"
set "XDG_CACHE_HOME=%~dp0.cache"
set "ERIS_AGENT_SERVICE_DISCOVERY=%~dp0.eris_state\agent_service.json"
set "ERIS_HOME=%~dp0.eris_home"
set "ERIS_STATE_DIR=%~dp0.eris_state"

rem Bat Live Studio + NPC Simulator (khong tu noi TikTok)
set "ERIS_LIVE_ENABLED=1"
set "ERIS_LIVE_AUTOSTART=0"
set "ERIS_LIVE_BATCH_SECONDS=5"

echo [1/2] Dang mo Cua So TikTok Live Simulator...
start "Eris Live Simulator" "%PYTHON%" "%~dp0tools\live_emulator_app.py"

echo [2/2] Kiem tra Eris Desktop...
tasklist /fi "imagename eq Godot_v4.7.2-stable_mono_win64.exe" 2>nul | find /i "Godot" >nul
if errorlevel 1 (
    set "GODOT=D:\Application\Godot_v4.7.2-stable_mono_win64\Godot_v4.7.2-stable_mono_win64.exe"
    if exist "%GODOT%" (
        echo Dang khoi chay Eris Desktop...
        start "Eris Live Desktop" "%GODOT%" --path "."
    )
)
