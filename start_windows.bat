@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo Python 3.12 wurde nicht gefunden. Bitte von python.org installieren und "Add Python to PATH" aktivieren.
    pause
    exit /b 1
  )
)
set "VENV_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PYTHON%" (
  echo Die virtuelle Python-Umgebung konnte nicht erstellt werden.
  pause
  exit /b 1
)
"%VENV_PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Die benoetigten Pakete konnten nicht installiert werden.
  pause
  exit /b 1
)
start "" http://127.0.0.1:8000
"%VENV_PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
