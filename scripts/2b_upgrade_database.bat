@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
findstr /b /c:"DB_MODE=local" .env >nul && call scripts\0b_start_database.bat
echo Upgrades the existing database. Nothing is deleted; safe to run again.
echo  1. adds chat history and structured case-record tables, and the performance indexes
echo  2. fills case records from spreadsheets already ingested (reads the originals from storage)
echo  3. improves the search index: whole table rows, document title on each passage (Ollama must be running;
echo     may take a while the first time, can be stopped and continued)
.venv\Scripts\python.exe -m database.migrate || goto :end
.venv\Scripts\python.exe -m preprocessing.backfill_records
.venv\Scripts\python.exe -m preprocessing.reindex
:end
pause
