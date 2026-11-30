@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\windows-source-setup.ps1"
if errorlevel 1 (
  echo Setup failed. Read the diagnostic above and rerun this file.
  if not defined VLOGCRAFT_NO_PAUSE pause
  exit /b 1
)
