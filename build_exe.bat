@echo off
REM ============================================================
REM  Build portable onedir exe for the Qt LED Hub
REM  (PySide6 + Vosk). Run from the repository root.
REM ============================================================

cd /d "%~dp0"

echo [1/2] Installing dependencies and PyInstaller...
python -m pip install -r requirements-dev.txt
if errorlevel 1 goto fail

echo [2/2] Building LED_Hub.exe from LED_Hub.spec...
python -m PyInstaller --noconfirm --clean LED_Hub.spec
if errorlevel 1 goto fail

echo NOTE: Vosk model is not stored in repo; app downloads it to %%LOCALAPPDATA%%\LEDHub\models or uses LEDHUB_VOSK_MODEL.

echo.
echo Build finished: dist\LED_Hub\LED_Hub.exe
pause
exit /b 0

:fail
echo ERROR: build failed. Check the output above.
pause
exit /b 1