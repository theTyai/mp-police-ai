@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
.venv\Scripts\python.exe -m preprocessing.generators.sample_data
pause
