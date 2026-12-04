@echo off
rem Runs from the project folder (one level above this scripts folder)
cd /d "%~dp0.."
echo Watches network connections. Only traffic to the Neon database and storage is expected.
powershell -ExecutionPolicy Bypass -File tools\network_check.ps1 -Seconds 120
pause
