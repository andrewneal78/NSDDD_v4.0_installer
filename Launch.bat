@echo off
rem NSDDD v4.0 - Windows launcher. Double-click to start the search page.
rem A plain batch file: Windows is removing VBScript and many organisations block it, so this replaces Launch.vbs
rem (which is kept for existing shortcuts). The window shows update progress and stays open while NSDDD runs: close it to stop.
setlocal EnableExtensions
cd /d "%~dp0"
title NSDDD v4.0

rem A Python to read install_config.json with: the install's own, then the Python launcher, then python on the PATH.
set "PYEXE="
set "PYARG="
if exist ".venv\Scripts\python.exe" set "PYEXE=.venv\Scripts\python.exe"
if not defined PYEXE if exist "venv\Scripts\python.exe" set "PYEXE=venv\Scripts\python.exe"
if not defined PYEXE where py >nul 2>&1 && set "PYEXE=py" && set "PYARG=-3"
if not defined PYEXE where python >nul 2>&1 && set "PYEXE=python"
if not defined PYEXE goto nopython

rem The Python the installer chose, when it is recorded and still there.
set "CHOSEN="
if exist install_config.json for /f "usebackq delims=" %%I in (`"%PYEXE%" %PYARG% -c "import json;print(json.load(open('install_config.json',encoding='utf-8')).get('python',''))" 2^>nul`) do set "CHOSEN=%%I"
rem (two plain lines, not a bracketed block: a path such as "C:\Program Files (x86)\..." would end the block early)
if defined CHOSEN if exist "%CHOSEN%" set "PYARG="
if defined CHOSEN if exist "%CHOSEN%" set "PYEXE=%CHOSEN%"

echo NSDDD v4.0: checking for updates, then launching. Keep this window open while you use NSDDD; close it to stop.
rem One line, parsed before it runs: an update may replace this file while Python runs, and cmd would otherwise read on in the new file.
"%PYEXE%" %PYARG% launch.py %* & exit /b

:nopython
echo Could not find Python for NSDDD. Run install.py again, or open Command Prompt in this folder and run:  python launch.py
pause
exit /b 1
