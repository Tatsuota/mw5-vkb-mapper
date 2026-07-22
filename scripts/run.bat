@echo off
REM Launch the MW5 VKB HOSAS Mapper.
REM Creates/uses a local virtual environment and installs pygame on first run.
REM This script lives in scripts\ -- the app root (and .venv) is the parent dir.

setlocal enableextensions
cd /d "%~dp0.."

REM If the venv already exists, just run it.
if exist ".venv\Scripts\python.exe" goto :run

REM --- Locate a real Python interpreter (avoid the Microsoft Store stub) ---
set "PY="

REM 1) py launcher
where py >nul 2>nul && set "PY=py"

REM 2) common winget / python.org install locations
if not defined PY (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\python.exe" set "PY=%%D\python.exe"
    )
)
if not defined PY (
    for /d %%D in ("%ProgramFiles%\Python3*") do (
        if exist "%%D\python.exe" set "PY=%%D\python.exe"
    )
)

if not defined PY goto :nopython

echo Creating virtual environment with: %PY%
%PY% -m venv .venv || goto :error
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r scripts\requirements.txt || goto :error

:run
".venv\Scripts\python.exe" -m mw5_vkb_mapper
goto :eof

:nopython
echo.
echo Could not find a real Python installation.
echo Install Python 3.10+ from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH"), then run this file again.
echo.
pause
goto :eof

:error
echo.
echo Setup failed. See the messages above.
pause
