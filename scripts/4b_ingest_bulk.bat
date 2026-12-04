@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Ingests data\bulk_docs (about 1 GB). Files already ingested are skipped, so you can stop and re-run.
echo Tip: run scripts\8_monitor_resources.bat in another window to record RAM / CPU / GPU during ingestion.
.venv\Scripts\python.exe -m preprocessing.pipeline --folder data\bulk_docs
pause
