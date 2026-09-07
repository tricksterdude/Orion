@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Install
if errorlevel 1 (
  echo.
  echo Orion setup did not complete. The message above explains what needs attention.
  pause
  exit /b 1
)
echo.
echo Orion setup completed. You can close this window.
pause
