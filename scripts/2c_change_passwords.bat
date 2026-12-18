@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Changes the password of the app accounts. No other data is touched.
.venv\Scripts\python.exe -m tools.change_passwords %1
pause
