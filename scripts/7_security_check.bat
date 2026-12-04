@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Runs the access-control, API and prompt-injection checks. API (5) must be running.
.venv\Scripts\python.exe -m tools.security_check --llm
pause
