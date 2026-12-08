@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 -m venv .venv || goto error
  ) else (
    python -m venv .venv || goto error
  )
)
.venv\Scripts\python.exe -c "import fastapi,uvicorn,jinja2,multipart,itsdangerous,PIL,google.auth,requests; from zoneinfo import ZoneInfo; ZoneInfo('Asia/Karachi')" >nul 2>nul
if errorlevel 1 (
  echo Installing required packages. Internet is needed for first setup.
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto error
)
.venv\Scripts\python.exe launch_portal.py %*
if errorlevel 1 goto error
exit /b 0
:error
echo Portal startup failed. Read the error above. Install Python 3.11+ if needed.
pause
exit /b 1
