@echo off
rem VolleyTrack launcher for Windows: runs everything inside WSL2 and opens the browser.
rem DE: VolleyTrack-Starter fuer Windows: startet alles in WSL2 und oeffnet den Browser.
rem
rem Override the defaults by setting these variables before calling the script.
rem DE: Standardwerte lassen sich ueber diese Variablen ueberschreiben.
rem   VT_DISTRO  WSL distribution name          (default: Ubuntu-24.04)
rem   VT_REPO    repo path relative to WSL home (default: projects/volleytrack)
setlocal EnableExtensions
title VolleyTrack
rem A shortcut may start us from a \\wsl$ path, which cmd cannot use as working directory.
rem DE: Ein Verknuepfungsstart von einem \\wsl$-Pfad ist als Arbeitsverzeichnis ungueltig.
cd /d "%USERPROFILE%"

if not defined VT_DISTRO set "VT_DISTRO=Ubuntu-24.04"
if not defined VT_REPO set "VT_REPO=projects/volleytrack"
set "VT_SH=%VT_REPO%/scripts/windows/vt-wsl.sh"
set "VT_WSL=wsl.exe -d %VT_DISTRO% --cd ~ -e bash %VT_SH%"
set "VT_URL=http://127.0.0.1:5173/"

echo.
echo  ==== VolleyTrack ====
echo.

where wsl.exe >nul 2>&1
if errorlevel 1 (
  echo [ERROR] wsl.exe not found. Install WSL first, see docs\SETUP.md.
  goto :fail
)

echo [1/5] Checking WSL distribution "%VT_DISTRO%" and the repository ...
wsl.exe -d %VT_DISTRO% --cd ~ -e test -f %VT_SH%
if errorlevel 1 (
  echo [ERROR] Cannot find ~/%VT_SH% in "%VT_DISTRO%".
  echo         Check the distribution name ^(wsl -l -v^) and set VT_DISTRO / VT_REPO.
  goto :fail
)

%VT_WSL% status
if not errorlevel 1 (
  echo VolleyTrack is already running. Opening the browser ...
  start "" "%VT_URL%"
  goto :done
)

echo [2/5] Dependencies and database migrations ...
%VT_WSL% setup
if errorlevel 1 (
  echo [ERROR] Setup failed, see the messages above.
  goto :fail
)

echo [3/5] Starting API, worker and frontend ...
where wt.exe >nul 2>&1
if errorlevel 1 goto :no_wt
rem Windows Terminal: one window, three tabs. ";" separates the wt sub-commands.
rem DE: Windows Terminal: ein Fenster, drei Tabs. ";" trennt die wt-Unterbefehle.
wt.exe -w new new-tab --title "VT API" %VT_WSL% api ; new-tab --title "VT Worker" %VT_WSL% worker ; new-tab --title "VT Frontend" %VT_WSL% frontend
goto :wait

:no_wt
rem Fallback without Windows Terminal: three separate console windows.
rem DE: Ohne Windows Terminal: drei einzelne Konsolenfenster.
start "VT API" %VT_WSL% api
start "VT Worker" %VT_WSL% worker
start "VT Frontend" %VT_WSL% frontend

:wait
echo [4/5] Waiting for the API and the frontend to answer ...
%VT_WSL% wait
if errorlevel 1 goto :fail

echo [5/5] Opening %VT_URL%
start "" "%VT_URL%"

:done
echo.
echo Done. Stop everything with stop.bat (or close the VolleyTrack tabs).
timeout /t 5 >nul
exit /b 0

:fail
echo.
pause
exit /b 1
