@echo off
cd /d "%~dp0"
echo Watches network connections. Only traffic to the Neon database and storage is expected.
powershell -ExecutionPolicy Bypass -File tools\network_check.ps1 -Seconds 120
pause
