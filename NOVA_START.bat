@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo NOVA is not installed yet. Run NOVA_SETUP.bat first.
  pause
  exit /b 1
)
start "NOVA Desktop" ".venv\Scripts\pythonw.exe" "nova_launcher.py"
exit /b 0
