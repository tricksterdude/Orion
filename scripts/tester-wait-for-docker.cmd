@echo off
setlocal EnableExtensions
title StreamGaffer: wait for Docker Desktop
cd /d "%~dp0"

echo.
echo This waits until Docker Desktop's Linux engine is up, lists
echo containers, then starts StreamGaffer so discovery can see them.
echo Copy this file to the tester PC if you want; it does not need
echo the Orion repo.
echo.

set "DOCKER_BIN=%ProgramFiles%\Docker\Docker\resources\bin"
set "DOCKER_DESKTOP=%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
set "LINUX_PIPE=\\.\pipe\dockerDesktopLinuxEngine"
set "WINDOWS_PIPE=\\.\pipe\docker_engine"
set "TRAY=%LOCALAPPDATA%\Programs\StreamGaffer\tray_app\tray_app.exe"

if exist "%DOCKER_BIN%\docker.exe" (
    set "PATH=%DOCKER_BIN%;%PATH%"
)

where docker >nul 2>&1
if errorlevel 1 (
    echo docker.exe was not found. Install Docker Desktop, then run this again.
    goto :fail
)

if not exist "%LINUX_PIPE%" if exist "%DOCKER_DESKTOP%" (
    echo Starting Docker Desktop...
    start "" "%DOCKER_DESKTOP%"
)

echo Waiting for the Linux engine pipe StreamGaffer uses...
set /a attempt=0

:wait
docker info >nul 2>&1
if not errorlevel 1 goto :ready

if exist "%WINDOWS_PIPE%" if not exist "%LINUX_PIPE%" (
    echo.
    echo Docker is in Windows container mode.
    echo StreamGaffer talks to dockerDesktopLinuxEngine.
    echo In Docker Desktop, switch to Linux containers, then run this again.
    goto :fail
)

set /a attempt+=1
if %attempt% GEQ 60 (
    echo.
    echo Timed out after about three minutes.
    echo Leave Docker Desktop open until it is idle, then run this again.
    goto :fail
)

echo [%attempt%/60] Engine not ready yet...
timeout /t 3 /nobreak >nul
goto :wait

:ready
echo.
echo Docker engine accepted docker info.
echo.
docker ps -a
if errorlevel 1 (
    echo docker ps failed after docker info succeeded.
    goto :fail
)

echo.
if not exist "%TRAY%" (
    echo StreamGaffer tray was not found at:
    echo   %TRAY%
    echo Install the MSI, then run this again so discovery can run
    echo against a live engine.
    goto :done
)

echo If StreamGaffer is already in the tray, right-click it, choose
echo Exit StreamGaffer, then press any key. Starting a second copy
echo will not reconnect Docker.
pause
start "" "%TRAY%" --open-dashboard
echo Started StreamGaffer. Open Operations and check Discovered services.

:done
echo.
pause
exit /b 0

:fail
echo.
pause
exit /b 1
