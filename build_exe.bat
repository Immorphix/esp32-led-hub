@echo off
REM ============================================================
REM  Build portable onedir exe for the Qt LED Hub
REM  (PySide6 + Vosk). Run from the repository root.
REM ============================================================

cd /d "%~dp0"

echo [1/3] Installing runtime dependencies and PyInstaller...
python -m pip install -r requirements.txt
if errorlevel 1 goto fail
python -m pip install --upgrade pyinstaller
if errorlevel 1 goto fail

echo [2/3] Building LED_Hub.exe from LED_Hub.spec...
python -m PyInstaller --noconfirm --clean LED_Hub.spec
if errorlevel 1 goto fail

echo [3/3] Copying the Vosk model next to the exe (if present)...
if exist "vosk-model-small-ru-0.22" (
    xcopy "vosk-model-small-ru-0.22" "dist\LED_Hub\vosk-model-small-ru-0.22\" /E /I /Y >nul
) else (
    echo NOTE: vosk-model-small-ru-0.22 not found; set LEDHUB_VOSK_MODEL at runtime.
)

echo.
echo Build finished: dist\LED_Hub\LED_Hub.exe
pause
exit /b 0

:fail
echo ERROR: build failed. Check the output above.
pause
exit /b 1