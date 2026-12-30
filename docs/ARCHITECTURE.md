# LED Hub — архитектура

## Прошивка (`firmware/src`)

PlatformIO собирает три роли из одного дерева: `gateway` (USB + SoftAP/STA + ESP-NOW + HTTP, без BLE), `node` (BLE-ленты + ESP-NOW, без web) и `allinone` (всё вместе на одной плате: шлюз + локальный узел с BLE-лентами). Общий код и роли разнесены по каталогам, `platformio.ini` исключает лишнее фильтрами (`gateway` — `led/`, `node/`; `node` — `web/`, `gateway/`; `allinone` собирает всё).

| Модуль | Назначение |
|---|---|
| `main.cpp` | Точка входа Arduino: `setup()/loop()`, очередь входящих кадров ESP-NOW, буфер и разбор строк UART, кнопка, статусный LED; вызывает функции роли. |
| `app/common.{h,cpp}` | Общие объекты (`g_link`, `g_registry`, `g_prefs`, `g_seq`, `g_baud`, `g_espNowKey`) и помощники (`isValidEspNowKey`, `generateEspNowKey`, `clampBright`). |
| `gateway/gateway.{h,cpp}` | Роль шлюза: Wi-Fi AP/STA, веб-секреты и веб-мастер, маршрутизация команд, gateway-serial, OTA узлов, сохранение MAC узлов. |
| `node/node.{h,cpp}` | Роль узла: BLE-ленты (`LedNetWf`), `applyLocal`, node-serial, приём OTA, скан каналов, статус мастеру. |
| `security/wifi_pass.{h,cpp}`, `wifi_pass_core.{h,cpp}` | Шифрование Wi-Fi пароля в NVS: SHA-256-CTR + тег, ключ из MAC платы. `wifi_pass_core` — чистый C++ с инъекцией платформы (MAC/random/SHA-256), `wifi_pass` — Arduino-обёртка. |
| `ota/gateway_ota.{h,cpp}`, `ota/node_ota.{h,cpp}` | Чистые state machine OTA: отправитель шлюза (OtaBlockSource/OtaTransport, ACK/ретраи/прогресс) и приёмник узла (NodeOtaBackend: seq/дубликаты/hash/reboot-window); адаптеры SPIFFS/ESP-NOW и esp_ota/PSA — в gateway.cpp/node.cpp. |
| `proto/frame.{h,cpp}` | ESP-NOW кадры: заголовок, payload, CRC16-CCITT, размеры структур (`static_assert`). |
| `proto/serial_proto.{h,cpp}` | Чистый парсер текстовых команд UART (без Arduino/ESP-NOW зависимостей). |
| `proto/status_json.{h,cpp}` | Агрегированный JSON статуса шлюза (`nodes[]` + совместимый `strips[]`). |
| `net/espnow_link.{h,cpp}` | ESP-NOW транспорт: отправка, ACK/ретраи, приём. |
| `net/registry.{h,cpp}` | Таблица узлов: HELLO/HELLO_ACK/Status, дедуп seq с wrap, таймауты; без Arduino-зависимостей, время передаётся параметром `nowMs`. |
| `led/lednetwf.{h,cpp}`, `led/lednetwf_proto.{h,cpp}` | BLE-протокол лент LEDnetWF (только узел); `lednetwf_proto` — чистые пакеты/checksum/MAC-хелперы. |
| `web/web_server.{h,cpp}`, `web/web_query.{h,cpp}`, `web/web_page.h` | HTTP/WebSocket/OTA веб-мастер (только шлюз); `web_query` — чистый разбор query `/api/cmd` (`parse_cmd_query`, `parse_long`). |

Поток данных: UART команда → `parse_serial_line()` → `gatewayHandleSerial()`/`nodeHandleSerial()`. У шлюза команда превращается в ESP-NOW кадр (`make_command`, ACK + ретраи) и уходит узлу(ам); узел применяет её (`applyLocal`) и шлёт `Status` обратно. Входящие кадры обеих ролей складываются в очередь (`enqueueFrame`) и разбираются в `loop()` через `gatewayHandleFrame()`/`nodeHandleFrame()`.

## Режим all-in-one (`ROLE_ALLINONE`, env `allinone`)

Один ESP32-S3 выполняет функции шлюза и локального узла:

- В `config.h` роль `ROLE_ALLINONE` включает макросы `LEDHUB_GATEWAY` и `LEDHUB_NODE`; `gateway.cpp` и `node.cpp` компилируются вместе, `main.cpp` вызывает `gatewaySetup()` (внутри неё — `nodeLocalBegin()`), `nodeLocalLoop()` + `gatewayLoop()`.
- Локальный узел: `node_id` из NVS (по умолчанию 1) регистрируется в `NodeRegistry` с синтетическим MAC `02:4C:45:44:48:55` до загрузки внешних `node_mac_*`; `nodeLocalSyncRegistry()` каждый цикл обновляет его `StatusPayload` из `LedNetWf` (ленты, BLE, MAC, uptime). Для приложения/веба/JSON это обычный узел с 4 лентами; внешние узлы занимают свободные id (при конфликте registry выдаёт следующий свободный id).
- Маршрутизация команд: `node <id> ...` → локально при `id == nodeLocalId()`, иначе ESP-NOW; без префикса (`on/rgb/bri`) → локальные ленты + все online внешние узлы; числовой префикс `1..4` без `node` → локальный слот (не legacy-узел); `scan` → локальный BLE-скан + внешние узлы; `node <local> mac S <mac>` / `mac clear` → локальный `LedNetWf`; `nodeid N`, `baud N`, `mode` обрабатываются локально; `wifi/web/espnow` — как у шлюза.
- Кнопка: короткое нажатие переключает локальные ленты, долгое — переподключает BLE; статусный LED показывает число online локальных лент.
- Self-OTA: `/api/ota` грузит образ в SPIFFS `/node.ota`, `/api/ota/start?node=<local_id>` запускает прошивку локальной платы в следующий OTA-раздел через `NodeOtaReceiver` (по 8×64 байта за цикл, SHA-256, reboot через 1.5 с); внешние узлы обновляются по ESP-NOW как раньше; self- и external-OTA взаимоисключающие (один `/node.ota`). Пока OTA активна/ожидает перезагрузку, загрузка `/api/ota` блокируется (`409 ota busy`), а новый OTA-запрос отклоняется.
- Радио: Wi-Fi AP+STA + NimBLE (4 соединения) + ESP-NOW делят один чип; ESP-NOW peer идёт через `WIFI_IF_AP`, канал следует за Wi-Fi; внешние узлы сканируют 1..11. В allinone BLE-скан переведён на пониженный duty cycle (interval 240 / window 48 вместо 100/99; из-за этого после сброса ленты подключаются ~15–20 с). Базовый живой тест (COM5, 2.8.0) пройден: Wi-Fi AP+STA + 2 BLE-ленты + ESP-NOW + веб + self-OTA одновременно. Ещё требуют проверки: 4 BLE-ленты, шифрованный ESP-NOW, смена канала роутера.

## Host-тесты прошивки

`firmware/test/` — пять Unity-сьютов на `[env:native]` (PlatformIO), собирают только чистые модули:
- `test_host/` — `proto/frame.cpp`, `proto/serial_proto.cpp`, `proto/status_json.cpp`, `net/registry.cpp` (+ заглушка `net/espnow_link_stub.cpp`): CRC/кадры, парсер UART-команд (включая пробелы в SSID/пароле), JSON статуса, registry (HELLO/HELLO_ACK/Status, seq-wrap, таймауты);
- `test_ota/` — `ota/gateway_ota.cpp`, `ota/node_ota.cpp`: передача/ретраи/дубликаты ACK/прогресс, OTA-приёмник (seq, дубликаты, hash/size, reboot-window);
- `test_wifi_pass/` — `security/wifi_pass_core.cpp` (fake Platform): формат blob, roundtrip, теги, hex, границы;
- `test_web_query/` — `web/web_query.cpp`: все действия/ошибки/приоритеты/clamp разбора `/api/cmd`;
- `test_lednetwf/` — `led/lednetwf_proto.cpp`: точные пакеты power/color alt/legacy, checksum, scale, MAC.

Всего 91 тест.

```powershell
cd firmware
pio test -e native
pio run -e allinone   # сборка единой прошивки (gateway + локальный node)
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
