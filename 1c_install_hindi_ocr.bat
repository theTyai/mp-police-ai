@echo off
cd /d "%~dp0"
echo Downloads Hindi OCR data into this project (no admin rights needed).
.venv\Scripts\python.exe -m tools.install_hindi_ocr
pause
