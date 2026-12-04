@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Database report: sizes, row counts, index advice. Refreshes query statistics. Changes no data.
echo (To build the optional vector index: .venv\Scripts\python.exe -m tools.optimize_db --vector-index)
.venv\Scripts\python.exe -m tools.optimize_db
pause
