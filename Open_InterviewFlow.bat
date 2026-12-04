@echo off
title InterviewFlow Launcher
cd /d "%~dp0backend"
powershell -NoProfile -Command "try { Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel% neq 0 (
    echo Starting InterviewFlow backend server...
    set DATABASE_URL=sqlite:///./interviewflow_local.db
    if not exist ".env" set EMAIL_DRY_RUN=true
    set ENABLE_SCHEDULER=true
    set AUTO_SEED_SAMPLE_DATA=true
    start "InterviewFlow Server" /min cmd /c ".\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000"
    timeout /t 3 /nobreak >nul
)
start "" "http://localhost:8000/login"
