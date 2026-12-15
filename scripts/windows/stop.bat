@echo off
rem Stops the VolleyTrack API, worker and frontend inside WSL2.
rem DE: Beendet API, Worker und Frontend von VolleyTrack in WSL2.
setlocal EnableExtensions
title VolleyTrack - stop
cd /d "%USERPROFILE%"

if not defined VT_DISTRO set "VT_DISTRO=Ubuntu-24.04"
if not defined VT_REPO set "VT_REPO=projects/volleytrack"

wsl.exe -d %VT_DISTRO% --cd ~ -e bash %VT_REPO%/scripts/windows/vt-wsl.sh stop
if errorlevel 1 (
  echo.
  pause
  exit /b 1
)
timeout /t 3 >nul
exit /b 0
