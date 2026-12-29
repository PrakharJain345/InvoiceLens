@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv || python -m venv .venv || goto fail
)
if not exist .venv\installed (
  .venv\Scripts\python -m pip install -r requirements.txt || goto fail
  echo ready > .venv\installed
)
start "" /b powershell -NoProfile -Command "Start-Sleep -Seconds 4; Start-Process 'http://127.0.0.1:8000'"
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1
:fail
pause
