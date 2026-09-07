@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Uninstall
if errorlevel 1 (
  echo.
  echo Orion removal did not complete. The message above explains what needs attention.
  pause
  exit /b 1
)
echo.
echo Orion shortcuts and automatic startup were removed.
echo Your Orion files, profile and private settings were preserved.
pause
