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
- Автопоиск: мастер шлёт `Hello`, узел отвечает `HelloAck` (MAC/прошивка/ленты), offline через 6 с.
- Реализовано: `config.h`, `common.h`, `proto/frame.*`, `proto/serial_proto.*`, `net/espnow_link.*`, `net/registry.*`, `led/lednetwf.*`, `main.cpp` (роли, кнопка, WS2812-индикатор, mac/scan/baud/nodeid).
- Оба env собираются. Прошиты: COM7 = gateway, COM5/COM6 = node.
- **Не сделано:** `nodeid 1` / `nodeid 2` на узлах, сквозной тест команд, веб-сервер (HTTP+WS), OTA.

## Python (ветка `refactor/architecture`)

- `ledhub/config.py` — `AppConfig`, сцены, load/save.
- `ledhub/voice/nlu.py` — фразы -> `Action`.
- `ledhub/hardware/protocol.py` — команды + `parse_line` -> `BoardEvent`.
- `ledhub/hardware/ports.py` — `port_score`, `candidate_order`.
- `ledhub/hardware/link.py` — `SerialLink` (поиск платы, baud 921600, события).
- `ledhub/domain/strips.py`, `domain/scenes.py` — состояние лент, fade, ночное окно.
- `ledhub/ui/theme.py` — палитра из старого Tk.
- `ledhub/app.py` — связка: команды, голос, события, ночной сценарий.
- Тесты: **127 зелёных**, включая characterization против старого `led_hub.py`.
- Qt (PySide6 6.12.1 установлен) ещё не начат; старый Tk-`led_hub.py` работает как есть.

## Strata / Qwen (локальная модель)

- Остановлена. `launch` качает shape-движок `q4_lite 0.1.76` (524 МБ, HIP rx9070); установлен `0.1.75.1`.
- Запуск с анимациями:
  `& "$env:LOCALAPPDATA\Strata\terminal\current\bin\strata.cmd" launch --family qwen4-35b-a3b --model Compact --context 32k --ple q4 --vision off --mtp auto --set prefill=8192 --set STRATA_HIP_WMMA=1 --restart`
- Конфиг: `%LOCALAPPDATA%\Strata\launch\compact-32k.json`; лог движка там же, `.engine.log`.
- API: `http://127.0.0.1:8080/v1`, провайдер `strata`.

## Ближайшие шаги

1. `nodeid 1` на COM5, `nodeid 2` на COM6; на COM7 `nodes` — оба должны быть ONLINE.
2. Проверить маршрутизацию: `1 on`, `2 rgb 255 0 0`, `bri 50`, общий `status`.
3. Веб-мастер: SoftAP + HTTP + WebSocket (на core 4.x предпочтительно `esp_http_server`; WS — отдельным лёгким сервером).
4. Qt-оболочка (PySide6): окно + 3 вкладки, тема из `ui/theme.py`, затем убрать Tk.
5. PyInstaller spec под пакет `ledhub` + `requirements.txt` (PySide6, pytest).
6. Хвосты из `TODO.md`: баг «затухание» в гейте, `time.sleep` в baud-negotiation, `errors=ignore` в serial.

## Правила работы

- Дробить задачи и делегировать: облако — `explore`/`general` с моделью `opencode-go/subq-savant-1.4-free`; локальные — `local-reader`/`local-shell`, строго по одному.
- Кириллица: консоль UTF-8 (`[Console]::OutputEncoding`), файлы читать инструментом `read`, не `Get-Content`.
- Файл ≤ 80 КБ читать целиком, больше — кусками по ~400 строк.
- GUI-приложение (Strata) запускает пользователь сам в cmd, чтобы видеть прогресс.
