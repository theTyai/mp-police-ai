@echo off
cd /d "%~dp0"
echo Ingests the 18 sample documents. Files already ingested are skipped.
echo (To delete ALL documents first: .venv\Scripts\python.exe -m preprocessing.pipeline --reset)
.venv\Scripts\python.exe -m preprocessing.pipeline
pause
