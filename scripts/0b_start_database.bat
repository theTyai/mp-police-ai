@echo off
rem Starts the local PostgreSQL 16 + pgvector database (WSL Ubuntu, listens on 127.0.0.1:5432 only).
rem WSL shuts Ubuntu down when no window uses it, so the database runs in its own minimised window:
rem "Sahayak database (WSL PostgreSQL)". Closing that window stops the database.
rem Safe to run again: does nothing if that window is open and the database answers.
set DISTRO=Ubuntu-24.04
tasklist /v /fi "imagename eq wsl.exe" | findstr /c:"Sahayak database" >nul
if %errorlevel%==0 (
  wsl -d %DISTRO% -u root -- pg_isready -h 127.0.0.1 -q && (echo Local database already running on 127.0.0.1:5432 & exit /b 0)
)
echo Starting local PostgreSQL in WSL %DISTRO% ...
start "Sahayak database (WSL PostgreSQL) - keep this window open" /min wsl -d %DISTRO% -u root -- bash -c "service postgresql start && echo PostgreSQL running on 127.0.0.1:5432 - keep this window open && exec sleep infinity"
for /l %%i in (1,1,30) do (
  ping -n 2 127.0.0.1 >nul
  wsl -d %DISTRO% -u root -- pg_isready -h 127.0.0.1 -q && (echo Local database ready. & exit /b 0)
)
echo ERROR: the local database did not start. Check:  wsl -d %DISTRO% -u root -- service postgresql status
exit /b 1
