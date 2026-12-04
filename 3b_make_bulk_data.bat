@echo off
cd /d "%~dp0"
echo Generates about 1 GB of SYNTHETIC documents in data\bulk_docs (takes about 5-10 minutes).
.venv\Scripts\python.exe -m preprocessing.generators.bulk_data --target-gb 1
pause
