@echo off
cd /d "%~dp0"
echo Upgrades the existing database. Nothing is deleted; safe to run again.
echo  1. adds chat history and structured case-record tables
echo  2. fills case records from spreadsheets already ingested (reads the originals from storage)
.venv\Scripts\python.exe -m database.migrate || goto :end
.venv\Scripts\python.exe -m preprocessing.backfill_records
:end
pause
