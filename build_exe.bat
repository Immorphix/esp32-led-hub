@echo off
REM ============================================================
REM  Build portable exe for LED_Hub (PyInstaller)
REM  Usage: just run this script from D:\RGB
REM ============================================================

cd /d "%~dp0"

echo [1/2] Upgrading pip and installing PyInstaller...
python -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo ERROR: failed to install PyInstaller.
    pause
    exit /b 1
)

echo [2/2] Building LED_Hub.exe from LED_Hub.spec...
python -m PyInstaller --noconfirm --clean LED_Hub.spec
if errorlevel 1 (
    echo ERROR: build failed. Check output above.
    pause
    exit /b 1
)

echo.
echo Build finished. Result: dist\LED_Hub\LED_Hub.exe
echo NOTE: copy the folder "vosk-model-small-ru-0.22" next to LED_Hub.exe
echo       (the model is NOT bundled into the exe).
pause
