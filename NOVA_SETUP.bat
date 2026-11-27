@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title NOVA Setup

echo ==============================================
echo       NOVA V15.5.0 - First Time Setup
echo ==============================================
echo.

set "PY_CMD="
where py >nul 2>nul
if %errorlevel%==0 (
  py -3.11 --version >nul 2>nul
  if not errorlevel 1 set "PY_CMD=py -3.11"
)
if not defined PY_CMD (
  where python >nul 2>nul
  if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
  echo Python not found.
  echo Install Python 3.11 x64 from https://www.python.org/downloads/windows/
  echo During setup, enable: Add python.exe to PATH and Python Launcher.
  pause
  exit /b 1
)

%PY_CMD% -c "import sys; assert (3,10) <= sys.version_info[:2] < (3,14), sys.version" >nul 2>nul
if errorlevel 1 (
  echo Unsupported Python version. Use Python 3.11 or 3.12, preferably 3.11.
  %PY_CMD% --version
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  %PY_CMD% -m venv .venv
  if errorlevel 1 goto :error
)

echo Upgrading pip...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :error

echo Installing NOVA core dependencies...
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :error

echo Installing NOVA desktop dashboard dependencies...
.venv\Scripts\python.exe -m pip install -r requirements-gui.txt
if errorlevel 1 goto :error

if not exist ".env" copy /Y ".env.example" ".env" >nul

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0create_shortcut.ps1" -ProjectRoot "%CD%" >nul 2>nul
echo.
echo Setup completed.
echo Use the NOVA Desktop shortcut or run NOVA_START.bat.
echo See NOVA_RUNBOOK.md for first run and configuration.
pause
exit /b 0

:error
echo.
echo Setup failed. Check the error above and your internet connection.
echo Nothing in runtime_state was deleted.
pause
exit /b 1
