# LED Hub — handoff (2026-12-08)

Краткий срез состояния. Подробности — в `TODO.md`, код — в репозитории.

## Железо

- 3× ESP32-S3 (QFN56 v0.2), 16 МБ flash, 8 МБ PSRAM, мост CH343 (VID 1A86 / PID 55D3).
- **COM7 — gateway**, MAC `1C:DB:D4:78:F3:64` (у ПК).
- **COM5 — node 1**, MAC `3C:0F:02:D6:6E:24`.
- **COM6 — node 2**, MAC `3C:0F:02:D8:79:88`.
- Ленты — BLE-контроллеры LEDnetWF, физически ни к чему не подключены (команды по воздуху).
- CSI-детекция движения отложена; дампы прошивок: `backups/com5_unknown.bin`, `backups/com6_csi_v0.8.8.bin` (оба 16 МБ, `esp32-csi-node 0.8.8`).

## Прошивка (`firmware/src`)

- Сборка: PlatformIO, pioarduino `61.04.00` (Arduino core 4.0.0 / IDF 6.1), NimBLE-Arduino `^2.6.0`, `partitions_16mb.csv` (nvs намеренно на `0x9000/0x6000`).
- Env: `gateway` (USB + SoftAP + ESP-NOW, BLE исключён через `build_src_filter`), `node` (BLE-ленты + ESP-NOW).
- Кадр ESP-NOW: `version, type, node, seq, len, payload, CRC16`; прикладной ACK + 3 ретрая по 80 мс.
- Протокол: `rgb` — базовый цвет, `bri` — яркость; узел масштабирует один раз (фикс двойного масштабирования в Qt/вебе).
- Автопоиск: мастер шлёт `Hello`, узел отвечает `HelloAck` (MAC/прошивка/ленты), offline через 6 с.
- Реализовано: `config.h`, `common.h`, `proto/frame.*`, `proto/serial_proto.*`, `net/espnow_link.*`, `net/registry.*`, `led/lednetwf.*`, `main.cpp` (роли, кнопка, WS2812-индикатор, mac/scan/baud/nodeid).
- Оба env собираются: Flash 15.8%/19.2%, RAM 14.7%/17.0%. Прошиты esptool 115200: COM7 = gateway (NVS baud 921600), COM5/COM6 = node (115200).
- `nodeid 1` (COM5) и `nodeid 2` (COM6) записаны в NVS, после reboot оба узла ONLINE на шлюзе.
- Проверено: `1 on`, `2 rgb 255 0 0`, `bri 50` доходят до узлов (см. баг адресации ниже).
- Веб-мастер: SoftAP `LED-Hub`, `esp_http_server`, `/` + `/api/state` + `/api/cmd` с токеном; кэш статусов, RSSI/яркость, очередь кадров; проверено с телефона.
- Диагностика: `info` (AP/IP/stations/http), `nodes`, `status json`.
- **Не сделано:** WebSocket, OTA, статический MAC fallback.

### Прошивка: грабли (Windows)

- `pio run -t upload` на 460800 зависает; рабочий путь — esptool напрямую на 115200 (или `upload_speed = 115200`).
- esptool печатает Unicode-прогресс: без `PYTHONIOENCODING=utf-8` / UTF-8 консоли падает `UnicodeEncodeError`.
- pyserial при открытии порта дёргает DTR→GPIO0 и оставляет ESP в DOWNLOAD: нужен `dtr=False` + импульс `rts=True/False` (реализовано в `tools/provision.py`).
- Провижининг: `python tools/provision.py --node COM5=1 --node COM6=2 --gateway COM7`.

## Python (ветка `refactor/architecture`)

- `ledhub/config.py` — `AppConfig`, сцены, load/save.
- `ledhub/voice/nlu.py` — фразы -> `Action`.
- `ledhub/hardware/protocol.py` — команды + `parse_line` -> `BoardEvent`.
- `ledhub/hardware/ports.py` — `port_score`, `candidate_order`.
- `ledhub/hardware/link.py` — `SerialLink` (поиск платы, baud 921600, события).
- `ledhub/domain/strips.py`, `domain/scenes.py` — состояние лент, fade, ночное окно.
- `ledhub/ui/theme.py` — палитра из старого Tk.
- `ledhub/app.py` — связка: команды, голос, события, ночной сценарий.
- Тесты: **131 зелёный**, включая characterization против старого `led_hub.py`; гейт «затухание» исправлен (`KNOWN_DIVERGENCES`).
- Qt (PySide6): MVP готов — `python -m ledhub`, окно + 3 вкладки (Управление/Сценарии/Устройства), serial-мост, DTR/RTS reset; голос и анимации ещё не перенесены.

## Strata / Qwen (локальная модель)

- Остановлена. `launch` качает shape-движок `q4_lite 0.1.76` (524 МБ, HIP rx9070); установлен `0.1.75.1`.
- Запуск с анимациями:
  `& "$env:LOCALAPPDATA\Strata\terminal\current\bin\strata.cmd" launch --family qwen4-35b-a3b --model Compact --context 32k --ple q4 --vision off --mtp auto --set prefill=8192 --set STRATA_HIP_WMMA=1 --restart`
- Конфиг: `%LOCALAPPDATA%\Strata\launch\compact-32k.json`; лог движка там же, `.engine.log`.
- API: `http://127.0.0.1:8080/v1`, провайдер `strata`.

## Free-LLM Router (пул бесплатных моделей)

- `C:\Users\Xboxmod\.free-llm\bin\free-llm.cmd` (v1.6.2), endpoint `http://127.0.0.1:4000/v1`, провайдер `free-llm` в OpenCode.
- Запуск: `free-llm start --daemon --port 4000 --host 127.0.0.1`; статус — `free-llm status`, модели — `free-llm models --ready`.
- Профили для субагентов: `auto`, `auto:coding`, `auto:smart`, `auto:fast`, `auto:long`, `auto:vision`, `auto:reasoning`, `auto:spread`.
- Квоты общие: при 3 параллельных агентах провайдеры уходят в cooldown («Every configured free model is busy»); запускать 1–2 задачи за раз.
- Автозапуск: `free-llm service install`.

## OpenCode-плагин oh-my-embedded

- Пакет 0.1.1 — только V1 API, в OpenCode V2 не грузится (`Plugin must export a default definition with an id and ... setup`). Запись `plugin` из `opencode.json` удалена.
- Ассеты установлены вручную в `~/.config/opencode`: агенты `embedded`, `hardware`, `review-hw` (frontmatter переведён на V2 `permissions`), команды `/flash`, `/debug`, `/review-firmware`, `/bom`, `/power-budget`, скиллы `embedded-engineer`, `embedded-review`, `firmware-debugger`, `pcb-designer`, `component-sourcer`, `circuit-simulator`.
- Калькуляторы плагина не перенесены; полный V2-адаптер — отдельная задача. `serial-mcp-server`/`mcp-server-gdb` не установлены (есть `cargo`/`uv`).

## Ближайшие шаги

1. STA-режим шлюза (APSTA), затем доступ к веб-мастеру с ПК по LAN; учесть канал ESP-NOW.
2. ~~`nodeid 1/2` и маршрутизация~~ — выполнено: оба узла ONLINE, команды доходят.
3. Веб-мастер: `esp_http_server`. WS подтверждён локально: `CONFIG_HTTPD_WS_SUPPORT=y` в `esp32s3/sdkconfig`, символы `httpd_ws_*` есть в `libesp_http_server.a`. MVP — `/api/state` раз в секунду + токен, затем WS.
4. Исправить адресацию node/strip: `2 rgb` должен красить узел 2 целиком (сейчас только вторую ленту).
5. Qt-оболочка (PySide6): окно + 3 вкладки, тема из `ui/theme.py`, затем убрать Tk.
6. PyInstaller spec под пакет `ledhub` (PySide6 и pytest уже в `requirements.txt`).
7. Перенести сценарии и анимации в приложение (fade/cycle/motion) без Tk.

## Правила работы

- Дробить задачи и делегировать: мелкие правки — `local-editor` (локальный qwen), разбор файлов — `local-reader`, сборки и команды — `local-shell`; локальные агенты строго по одному.
- Простые задачи (поиск в интернете, мелкое чтение) — бесплатным моделям `explore`/`general` (`opencode-go/subq-savant-1.4-free`).
- Архитектура, дизайн решений и приёмка — на главном агенте.
- Кириллица: консоль UTF-8 (`[Console]::OutputEncoding`), файлы читать инструментом `read`, не `Get-Content`.
- Файл ≤ 80 КБ читать целиком, больше — кусками по ~400 строк.
- GUI-приложение (Strata) запускает пользователь сам в cmd, чтобы видеть прогресс.
- Релиз: v2.0.0 (тег в git, `RELEASE_NOTES_v2.0.0.md`, артефакты gateway/node).
