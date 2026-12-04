@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m preprocessing.generators.sample_data
pause
