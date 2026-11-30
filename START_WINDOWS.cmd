@echo off
setlocal
cd /d "%~dp0"
set "runtime=%~dp0.venv-source\Scripts\python.exe"
if not exist "%runtime%" goto :setup
"%runtime%" -I "%~dp0packaging\windows-source-check.py"
if errorlevel 1 goto :setup
"%runtime%" "%~dp0server.py" %*
exit /b %errorlevel%
:setup
echo Run INSTALL_WINDOWS_DEPS.cmd once in this extracted folder, then start again.
if not defined VLOGCRAFT_NO_PAUSE pause
exit /b 1
