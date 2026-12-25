@echo off
rem Removes a forgotten password of VolleyTrack. Matches and statistics stay.
rem DE: Entfernt ein vergessenes Passwort von VolleyTrack. Spiele und Statistik bleiben.
setlocal EnableExtensions
title VolleyTrack - reset password
cd /d "%USERPROFILE%"

if not defined VT_DISTRO set "VT_DISTRO=Ubuntu-24.04"
if not defined VT_REPO set "VT_REPO=projects/volleytrack"

echo This removes the password of VolleyTrack. Matches and statistics stay.
choice /c YN /m "Remove the password"
if errorlevel 2 exit /b 0

wsl.exe -d %VT_DISTRO% --cd ~ -e bash %VT_REPO%/scripts/windows/vt-wsl.sh reset-password
echo.
pause
