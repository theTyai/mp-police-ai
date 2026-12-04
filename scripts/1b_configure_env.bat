@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Sets up .env: Neon connection string, Neon storage credential, strong role passwords.
echo Secret inputs are hidden. Values are saved only in .env on this computer.
.venv\Scripts\python.exe -m tools.configure_env
pause
