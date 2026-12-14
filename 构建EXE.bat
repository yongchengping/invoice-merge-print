@echo off
setlocal
cd /d "%~dp0"

python -m PyInstaller --noconfirm --clean build.spec
if errorlevel 1 (
    echo.
    echo Build failed. Please install dependencies first:
    echo     pip install -r requirements-dev.txt
    echo.
    pause
    exit /b 1
)

copy /Y "dist\*.exe" "." >nul || exit /b 1
echo.
echo Build complete. Use python tools\build_source.py for the separate source release.
pause
