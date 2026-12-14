@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"

echo ==========================================
echo   Starting CKMapper...
echo   Human in the Loop by Design - McMaster University
echo ==========================================
echo.

rem ---- 1. Prerequisites -------------------------------------------------
set "PY="
python -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3,11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
if not defined PY (
  py -3.12 -c "pass" >nul 2>&1 && set "PY=py -3.12"
)
if not defined PY (
  py -3.11 -c "pass" >nul 2>&1 && set "PY=py -3.11"
)
if not defined PY (
  echo [ERROR] Python 3.11 or newer was not found.
  echo         Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
  echo         then double-click this file again.
  pause
  exit /b 1
)

node -e "process.exit(Number(process.versions.node.split('.')[0]) >= 18 ? 0 : 1)" >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js 18 or newer was not found.
  echo         Install it from https://nodejs.org/ and then double-click this file again.
  pause
  exit /b 1
)
where npm >nul 2>&1
if errorlevel 1 (
  echo [ERROR] npm was not found. It is installed together with Node.js: https://nodejs.org/
  pause
  exit /b 1
)
echo [OK] Python, Node.js and npm found.

rem ---- 2. backend\.env ----------------------------------------------------
if not exist "%BACKEND%\.env" (
  copy "%BACKEND%\.env.example" "%BACKEND%\.env" >nul
  echo.
  echo [ACTION NEEDED] backend\.env was created from .env.example.
  echo   Open it and set MONGODB_URL ^(MongoDB Atlas^) and your OPENROUTER_API_KEY, then run this file again.
  if not defined CKMAPPER_NO_BROWSER start "" notepad "%BACKEND%\.env"
  pause
  exit /b 1
)

rem ---- 3. Database: MongoDB (everything lives there) ----------------------
findstr /B /C:"MONGODB_URL=" "%BACKEND%\.env" >nul
if errorlevel 1 (
  echo [ACTION NEEDED] MONGODB_URL is missing in backend\.env ^(CKMapper keeps everything in MongoDB^).
  echo   Add MONGODB_URL and MONGODB_DB as in backend\.env.example, then run this file again.
  if not defined CKMAPPER_NO_BROWSER start "" notepad "%BACKEND%\.env"
  pause
  exit /b 1
)
findstr /B /C:"MONGODB_URL=mongodb+srv://USER:PASSWORD" "%BACKEND%\.env" >nul
if not errorlevel 1 (
  echo [ACTION NEEDED] MONGODB_URL in backend\.env is still the placeholder.
  echo   Paste your MongoDB Atlas connection string ^(see README^), then run this file again.
  if not defined CKMAPPER_NO_BROWSER start "" notepad "%BACKEND%\.env"
  pause
  exit /b 1
)

rem ---- 4. Backend --------------------------------------------------------
if not exist "%BACKEND%\.venv\Scripts\python.exe" (
  echo Creating Python virtual environment...
  %PY% -m venv "%BACKEND%\.venv"
  if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    pause
    exit /b 1
  )
)
fc /b "%BACKEND%\requirements.txt" "%BACKEND%\.venv\requirements.installed" >nul 2>&1
if errorlevel 1 (
  echo Installing backend requirements ^(first run can take a few minutes^)...
  "%BACKEND%\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%BACKEND%\requirements.txt"
  if errorlevel 1 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
  )
  copy /y "%BACKEND%\requirements.txt" "%BACKEND%\.venv\requirements.installed" >nul
)

echo Checking that MongoDB answers...
pushd "%BACKEND%"
".venv\Scripts\python.exe" -m app.check_db
if errorlevel 1 (
  popd
  pause
  exit /b 1
)
popd

netstat -ano | findstr /R /C:":8000 .*LISTENING" >nul
if not errorlevel 1 (
  echo Backend is already running on port 8000 - not starting a second one.
) else (
  start "CKMapper Backend" /D "%BACKEND%" cmd /k ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
)

rem ---- 5. Frontend -------------------------------------------------------
if not exist "%FRONTEND%\node_modules" (
  echo Installing frontend packages...
  pushd "%FRONTEND%"
  call npm install
  if errorlevel 1 (
    popd
    echo [ERROR] npm install failed.
    pause
    exit /b 1
  )
  popd
)
netstat -ano | findstr /R /C:":5173 .*LISTENING" >nul
if not errorlevel 1 (
  echo Frontend is already running on port 5173 - not starting a second one.
) else (
  start "CKMapper Frontend" /D "%FRONTEND%" cmd /k "npm run dev"
)

rem ---- 6. Wait for both servers, open browser ------------------------------
echo Waiting for the servers to respond...
powershell -NoProfile -Command "$ok=$false; for($i=0;$i -lt 90 -and -not $ok;$i++){ try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8000/api/health | Out-Null; Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:5173 | Out-Null; $ok=$true } catch { Start-Sleep -Seconds 1 } }; if(-not $ok){ exit 1 }"
if errorlevel 1 (
  echo [ERROR] The servers did not respond in time. Check the two CKMapper windows for errors.
  pause
  exit /b 1
)

echo.
echo CKMapper is running: http://localhost:5173
echo Close the "CKMapper Backend" and "CKMapper Frontend" windows ^(or run stop-ckmapper.bat^) to stop.
if not defined CKMAPPER_NO_BROWSER start "" http://localhost:5173
endlocal
exit /b 0

