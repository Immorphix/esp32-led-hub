@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PORT=%~1"
if "%PORT%"=="" set "PORT=COM7"

echo =========================================
echo  Прошивка ESP32-S3 LED Hub на %PORT%
echo =========================================
echo.

python -m esptool --chip esp32s3 --port %PORT% --baud 921600 ^
  --before default-reset --after hard-reset write-flash -z ^
  --flash-mode keep --flash-freq keep --flash-size keep ^
  0x0 "bin\led_hub.ino.bootloader.bin" ^
  0x8000 "bin\led_hub.ino.partitions.bin" ^
  0xe000 "bin\boot_app0.bin" ^
  0x10000 "bin\led_hub.ino.bin"

if errorlevel 1 (
    echo.
    echo [ОШИБКА] Прошивка не удалась.
    pause
) else (
    echo.
    echo [OK] Прошивка записана.
    pause
)
