@echo off
REM Build a standalone, windowed MW5-VKB-Mapper.exe (no console window).
REM Output: ..\MW5-VKB-Mapper.exe  (double-click it - no run.bat needed)
REM All the build logic lives in build.py -- this is just a thin wrapper.
REM The app root (and its .venv) is the PARENT of this scripts\ folder.

setlocal enableextensions

if not exist "%~dp0..\.venv\Scripts\python.exe" (
    echo No virtual environment found. Run scripts\run.bat once first to create it.
    pause
    goto :eof
)

"%~dp0..\.venv\Scripts\python.exe" "%~dp0build.py" || goto :error
pause
goto :eof

:error
echo.
echo Build failed. See the messages above.
pause
