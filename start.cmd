@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0start.ps1"
if errorlevel 1 (
  pause
  exit /b 1
)
if not defined QA_PORT set QA_PORT=8180
start "" "http://127.0.0.1:%QA_PORT%/"
