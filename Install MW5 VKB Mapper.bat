@echo off
REM Installs MW5 VKB Mapper as a standalone app: copies MW5-VKB-Mapper.exe
REM into a per-user install directory and creates Desktop + Start Menu shortcuts.
REM No admin rights, no Python required on this machine.

setlocal enableextensions
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1"

pause
