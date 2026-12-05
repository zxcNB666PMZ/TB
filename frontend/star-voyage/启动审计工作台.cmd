@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-workspace.ps1"
if errorlevel 1 (
  echo Workspace could not start. See server-error.log.
  pause
  exit /b 1
)
start "" "http://127.0.0.1:8765"
