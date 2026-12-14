@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0store\build_msix.ps1" -Interactive
set "result=%errorlevel%"
pause
exit /b %result%
