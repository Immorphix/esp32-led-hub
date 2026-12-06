@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo =========================================
echo Запуск ESP32 LED Hub с голосовым управлением
echo =========================================
echo.
python led_hub.py
if %errorlevel% neq 0 (
    echo.
    echo [ОШИБКА] Программа завершилась с ошибкой. 
    echo Проверь консоль выше.
    pause
)