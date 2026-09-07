@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Repair
if errorlevel 1 (
  echo.
  echo Orion repair did not complete. The message above explains what needs attention.
  pause
  exit /b 1
)
echo.
echo Orion repair completed. You can close this window.
pause
