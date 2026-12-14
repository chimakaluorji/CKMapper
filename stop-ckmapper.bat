@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
echo Stopping CKMapper...

taskkill /FI "WINDOWTITLE eq CKMapper Backend*" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq CKMapper Frontend*" /T /F >nul 2>&1

rem Fallback: stop whatever still listens on the CKMapper ports
for %%P in (8000 5173) do (
  for /f "tokens=5" %%I in ('netstat -ano ^| findstr /R /C:":%%P .*LISTENING"') do (
    taskkill /PID %%I /T /F >nul 2>&1
  )
)

where docker >nul 2>&1
if not errorlevel 1 (
  docker ps --format "{{.Names}}" 2>nul | findstr /C:"ckmapper-db" >nul
  if not errorlevel 1 (
    pushd "%ROOT%"
    docker compose stop
    popd
  )
)

echo CKMapper stopped.
ping -n 3 127.0.0.1 >nul
endlocal
