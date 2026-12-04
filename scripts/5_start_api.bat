@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo MP Police Sahayak: http://127.0.0.1:8000  (loopback only). Keep this window open.
start "" cmd /c "timeout /t 6 >/dev/null & start http://127.0.0.1:8000"
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
pause
