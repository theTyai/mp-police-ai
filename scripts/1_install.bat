@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo === Creating Python virtual environment (.venv) ===
where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
if not exist .venv\Scripts\python.exe (echo Python not found. Install Python 3.11 or 3.12 and tick "Add to PATH". & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
echo Next: run scripts\1b_configure_env.bat, then scripts\0_check_prereqs.bat
pause
