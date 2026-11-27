@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "PID_FILE=runtime_state\logs\streamlit.pid"
if not exist "%PID_FILE%" (
  echo No NOVA process id file found. Use Stop in NOVA Desktop Launcher.
  pause
  exit /b 0
)
set "NOVA_PID="
for /f "usebackq tokens=* delims=" %%P in ("%PID_FILE%") do set "NOVA_PID=%%P"
if not defined NOVA_PID goto :stale

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop_nova.ps1" -ProcessId %NOVA_PID%
if errorlevel 1 (
  echo Process was not stopped. Use Stop in NOVA Desktop Launcher or inspect the PID file.
  pause
  exit /b 1
)
del /q "%PID_FILE%" >nul 2>nul
echo NOVA dashboard process stopped.
pause
exit /b 0
:stale
echo Invalid process id file. No process was stopped.
pause
exit /b 1
