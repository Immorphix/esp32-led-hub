# LED Hub — история релизов и выполненного

## Релизы

- **v2.8.0** — текущий релиз (тег `v2.8.0`), GitHub Release с ассетами `ledhub-2.8.0-windows-x64.zip`, `ledhub-2.8.0-gateway.zip`, `ledhub-2.8.0-node.zip`, `ledhub-2.8.0-allinone.zip` и `vosk-model-small-ru-0.22.zip`; рефакторинг прошивки на модули и host-тесты (91), режим all-in-one (экспериментально), авто-добавление BLE-устройств из списка активных в приложении, P3 (пробелы в SSID/пароле), broadcast-команды для голоса, CI сборки прошивок.
- **v2.7.2** — предыдущий релиз (тег `v2.7.2`), GitHub Release с ассетами `ledhub-2.7.2-windows-x64.zip`, `ledhub-2.7.2-gateway.zip`, `ledhub-2.7.2-node.zip` и `vosk-model-small-ru-0.22.zip`; security-аудит: OTA SHA-256, фильтр ESP-NOW, веб-токен в заголовке `X-LEDHub-Token` (query больше не принимается), шифрование Wi-Fi пароля в NVS, атомарный конфиг с `.bak`. Включает накопленные после v2.7.1 исправления надёжности и безопасности: пауза в простое SerialLink, symlink-защита zip, серверный буфер WebSocket-статуса, отложенное сохранение яркости в NVS, проверка свободного места SPIFFS перед OTA, защита VoiceService.stop от второго worker, полная отдача веб-страницы чанками и WebSocket-рассылка через `httpd_get_client_list`, проверка фактического `softAPSSID` в `ensureAp`.
- **v2.7.1** — предыдущий релиз (тег `v2.7.1`), GitHub Release с ассетами `ledhub-2.7.1-windows-x64.zip`, `ledhub-2.7.1-gateway.zip`, `ledhub-2.7.1-node.zip` и `vosk-model-small-ru-0.22.zip`; главное — выбор реальных лент для встроенных Night/PIR и совместимость со старыми конфигами.
- **v2.7.0** — предыдущий релиз (коммит `8a9ae0b`), GitHub Release с ассетами `ledhub-2.7.0-windows-x64.zip`, `ledhub-2.7.0-gateway.zip`, `ledhub-2.7.0-node.zip` и `vosk-model-small-ru-0.22.zip`.
- **v2.6.0** — тег на `main`, GitHub Release с ассетами `ledhub-2.6.0-{gateway,node}.zip` (SHA-256 в релиз-нотах): https://github.com/Immorphix/esp32-led-hub/releases/tag/v2.6.0
- **v2.2.0** — тег на `main`, GitHub Release с ассетами `ledhub-2.2.0-{gateway,node}.zip` (SHA-256 в релиз-нотах): https://github.com/Immorphix/esp32-led-hub/releases/tag/v2.2.0
- **v2.1.0** — тег `v2.1.0` (коммит `cbb008f`), GitHub Release опубликован 2026-12-08 с ассетами `ledhub-2.1.0-{gateway,node}.zip` (SHA-256 в релиз-нотах). Архивы есть только в GitHub Releases, локальных копий нет.
- **v2.0.0** — тег `eca49f7`, GitHub Release с gateway/node zip.

## Архив TODO: что сделано

- [x] Ветка `refactor/architecture`, baseline, `.gitignore`
- [x] Characterization-тесты (голос, протокол, порты), пакет `ledhub`
- [x] `config.py`, `voice/nlu.py`, `hardware/protocol.py`, `ports.py`, `link.py`
- [x] `domain/strips.py`, `domain/scenes.py`, `ui/theme.py`, `app.py`
- [x] Фикс гейта «затухание» + `KNOWN_DIVERGENCES`, тесты **131 зелёный**
- [x] PlatformIO pioarduino 61.04.00, NimBLE 2.6, 16 МБ разделы
- [x] Прошивка gateway/node, ESP-NOW автопоиск, ACK+3 ретрая, nodeid в NVS
- [x] Прошивка трёх плат (115200), `nodeid 1/2`, оба узла ONLINE
- [x] Маршрутизация `1 on`/`2 rgb`/`bri` на узел и обе ленты
- [x] Ревью прошивки: очередь кадров, дедуп после ребута, санитизация fw, strtol
- [x] Веб-мастер: SoftAP, `esp_http_server`, `/`, `/api/state`, `/api/cmd` с токеном
- [x] Кэш статусов узлов, RSSI/яркость/uptime, JSON 6 КБ
- [x] STA/APSTA: `wifi ssid/pass/off/status`, `tools/set_wifi.py`, `sta_ip` в JSON/на странице
- [x] Узлы сканируют каналы и находят шлюз после смены канала/ребута
- [x] BLE-статус по лентам (`WireStrip.ble`), бейджи `BLE`/`нет BLE` и `BLE: N/4` на странице
- [x] Проверен failover: выключение узла-держателя BLE → резерв подхватывает за ~11 с
- [x] Qt MVP: `python -m ledhub`, 3 вкладки, serial-мост, DTR/RTS, порт/baud, названия лент
- [x] Фикс двойного масштабирования: `rgb` базовый + `bri`, масштабирует прошивка
- [x] Релиз v2.0.0 (тег `eca49f7`, release notes, zip gateway/node)
- [x] README переписан под 2.0 (прошивка, provision, set_wifi, поиск IP, веб)
- [x] Релиз v2.6.0: тег, GitHub Release, zip gateway/node, SHA-256 в релиз-нотах
- [x] Релиз v2.7.0: автоскачивание Vosk-модели, portable config, приоритет gateway, упаковка релизов, пользовательские docs
- [x] Релиз v2.7.1: выбор реальных лент для встроенных Night/PIR (TargetPicker, targets, общий профиль PIR, легаси-совместимость)
- [x] Релиз v2.7.2: security-аудит (OTA SHA-256, фильтр ESP-NOW, веб-токен в заголовке, шифрование Wi-Fi пароля в NVS, атомарный конфиг), исправления надёжности
