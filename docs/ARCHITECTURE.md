# LED Hub — архитектура

## Прошивка (`firmware/src`)

PlatformIO собирает две роли из одного дерева: `gateway` (USB + SoftAP/STA + ESP-NOW + HTTP, без BLE) и `node` (BLE-ленты + ESP-NOW, без web). Общий код и роли разнесены по каталогам, `platformio.ini` исключает лишнее фильтрами (`gateway` — `led/`, `node/`; `node` — `web/`, `gateway/`).

| Модуль | Назначение |
|---|---|
| `main.cpp` | Точка входа Arduino: `setup()/loop()`, очередь входящих кадров ESP-NOW, буфер и разбор строк UART, кнопка, статусный LED; вызывает функции роли. |
| `app/common.{h,cpp}` | Общие объекты (`g_link`, `g_registry`, `g_prefs`, `g_seq`, `g_baud`, `g_espNowKey`) и помощники (`isValidEspNowKey`, `generateEspNowKey`, `clampBright`). |
| `gateway/gateway.{h,cpp}` | Роль шлюза: Wi-Fi AP/STA, веб-секреты и веб-мастер, маршрутизация команд, gateway-serial, OTA узлов, сохранение MAC узлов. |
| `node/node.{h,cpp}` | Роль узла: BLE-ленты (`LedNetWf`), `applyLocal`, node-serial, приём OTA, скан каналов, статус мастеру. |
| `security/wifi_pass.{h,cpp}` | Шифрование Wi-Fi пароля в NVS: SHA-256-CTR + тег, ключ из MAC платы. |
| `proto/frame.{h,cpp}` | ESP-NOW кадры: заголовок, payload, CRC16-CCITT, размеры структур (`static_assert`). |
| `proto/serial_proto.{h,cpp}` | Чистый парсер текстовых команд UART (без Arduino/ESP-NOW зависимостей). |
| `proto/status_json.{h,cpp}` | Агрегированный JSON статуса шлюза (`nodes[]` + совместимый `strips[]`). |
| `net/espnow_link.{h,cpp}` | ESP-NOW транспорт: отправка, ACK/ретраи, приём. |
| `net/registry.{h,cpp}` | Таблица узлов: HELLO/HELLO_ACK/Status, дедуп seq с wrap, таймауты; без Arduino-зависимостей, время передаётся параметром `nowMs`. |
| `led/lednetwf.{h,cpp}` | BLE-протокол лент LEDnetWF (только узел). |
| `web/web_server.{h,cpp}`, `web/web_page.h` | HTTP/WebSocket/OTA веб-мастер (только шлюз). |

Поток данных: UART команда → `parse_serial_line()` → `gatewayHandleSerial()`/`nodeHandleSerial()`. У шлюза команда превращается в ESP-NOW кадр (`make_command`, ACK + ретраи) и уходит узлу(ам); узел применяет её (`applyLocal`) и шлёт `Status` обратно. Входящие кадры обеих ролей складываются в очередь (`enqueueFrame`) и разбираются в `loop()` через `gatewayHandleFrame()`/`nodeHandleFrame()`.

## Host-тесты прошивки

`firmware/test/test_host/` — Unity-тесты на `[env:native]` (PlatformIO), собирают только чистые модули: `proto/frame.cpp`, `proto/serial_proto.cpp`, `proto/status_json.cpp`, `net/registry.cpp`. Покрыты CRC/кадры, парсер всех текстовых команд (включая пробелы в SSID/пароле), JSON статуса (включая обрезку буфера), registry (HELLO/HELLO_ACK/Status, seq-wrap, таймауты, заполнение таблицы).

```powershell
cd firmware
pio test -e native
```

Native-платформа использует системный GCC (на Windows — MSYS2/MinGW, в WSL/CI — системный `g++`). В `.github/workflows/ci.yml` job `firmware` на `ubuntu-latest` запускает `pio test -e native`, затем `pio run -e gateway` и `pio run -e node`.

## Python-приложение (`ledhub/`)

- `app.py` — слой приложения: команды протокола, слоты реальных лент, голос, события.
- `config.py` — `AppConfig`, сцены, `target_mac`, пользовательские сценарии, атомарное сохранение с `.bak`.
- `hardware/` — `protocol.py` (разбор строк платы), `ports.py`, `link.py` (`SerialLink`, DTR/RTS, автобаud).
- `domain/` — `strips.py`, `scenes.py`, `animations.py`, `scenario_player.py`, `targets.py` (чистая логика без Qt/serial).
- `voice/` — `nlu.py` (разбор фраз), `recognition.py` (Vosk-worker), `model_manager.py`.
- `ui/qt/` — PySide6-окно, вкладки «Управление/Сценарии/Устройства», `animation_controller.py`, `voice_service.py`, редактор/мастер сценариев.

Тесты приложения — `tests/` (pytest, offscreen Qt, fake Vosk backend, без COM/сети).

## Инструменты, релиз, документация

- `tools/` — `provision.py`, `set_wifi.py`, `download_vosk_model.py`, `make_release.py`, `verify_release.py`.
- `docs/PROTOCOL.md` — спецификация протоколов (ESP-NOW, UART, JSON, HTTP/WS, NVS).
- `docs/protocol_manifest.json` + `tools/gen_protocol_manifest.py` — манифест констант (`FW_VERSION`, `PROTO_VERSION`, `STRIP_COUNT`, размеры кадра/payload, enum'ы), генерируется из `firmware/src/config.h` и `proto/frame.h`; тест `tests/test_protocol_manifest.py` не даёт манифесту разойтись с прошивкой (`--write` / `--check`).
- `docs/DEVELOPER.md` — сборка/прошивка/эксплуатация; `docs/HISTORY.md` — история релизов и выполненного; `docs/SIGNING.md`, `docs/SPEECH_MODELS.md`.
- `README.md` — пользовательская инструкция; `HANDOFF.md` — краткая точка входа для нового чата; `TODO.md` — актуальные задачи.
