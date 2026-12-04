@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Creates (or RESETS) the prototype tables, roles, RLS policies and demo users
echo in the database set in .env (DB_MODE=neon: cloud-hosted for this prototype only).
pause
.venv\Scripts\python.exe -m database.setup
pause
