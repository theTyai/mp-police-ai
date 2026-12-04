@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Unit tests (no database, no model needed).
.venv\Scripts\python.exe -m unittest discover -s tests -v
pause
