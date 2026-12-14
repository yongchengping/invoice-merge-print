@echo off
setlocal
cd /d "%~dp0"

rem Prefer the packaged executable (the only .exe in this folder).
if exist "*.exe" (
    for %%F in ("*.exe") do (
        start "" "%%~fF"
        exit /b 0
    )
)

rem Fallback: run from source with Python.
where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw "app.py"
    exit /b 0
)

where python >nul 2>nul
if not errorlevel 1 (
    start "" python "app.py"
    exit /b 0
)

echo.
echo Could not find the application exe or a Python installation.
echo Please run the exe directly, or install Python 3.8+ and run:
echo     pip install -r requirements.txt
echo     python app.py
echo.
pause
