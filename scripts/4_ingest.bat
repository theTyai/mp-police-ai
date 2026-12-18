@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
findstr /b /c:"DB_MODE=local" .env >nul && call scripts\0b_start_database.bat
echo Ingests the 18 sample documents. Files already ingested are skipped.
echo (To delete ALL documents first: .venv\Scripts\python.exe -m preprocessing.pipeline --reset)
.venv\Scripts\python.exe -m preprocessing.pipeline
pause
