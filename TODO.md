# LED Hub — список дел

## Готово

- [x] Ветка `refactor/architecture`, базовый коммит, `.gitignore` (build_fw, backups, .pio)
- [x] Characterization-тесты: голос (32 фразы), протокол (15 строк), порты
- [x] `ledhub/voice/nlu.py` — разбор фраз в `Action`
- [x] `ledhub/hardware/protocol.py` — команды + `parse_line` -> `BoardEvent`
- [x] `ledhub/hardware/ports.py` — `port_score`, `candidate_order`
- [x] `ledhub/config.py` — `AppConfig`, сцены, load/save
- [x] `ledhub/domain/strips.py` — `StripState`, fade/lerp, cycle
- [x] `ledhub/domain/scenes.py` — ночное окно, цели, `plan_night_action`
- [x] PlatformIO + pioarduino 61.04.00, NimBLE >= 2.6.0, 16 МБ раздел
- [x] Сборка текущей прошивки: `gateway` SUCCESS, 612 КБ
- [x] Дампы flash: COM6 (CSI v0.8.8), COM5 (неизвестная) -> `backups/`
- [x] `ledhub/hardware/link.py` — serial-поток, detect_board, baud-negotiation, события
- [x] Фикс гейта «затухание»: корни в `GATE_ROOTS`, `KNOWN_DIVERGENCES`, 131 тест зелёный
- [x] Сборка прошивки: `gateway` и `node` без ошибок и предупреждений
- [x] Прошивка трёх плат (esptool, 115200) + `nodeid 1/2`, оба узла ONLINE
- [x] Сквозная маршрутизация: `1 on`, `2 rgb 255 0 0`, `bri 50` доходят до узлов
- [x] Веб-мастер шлюза: `esp_http_server`, `/`, `/api/state`, `/api/cmd` с токеном, страница проверена с телефона
- [x] Ревью прошивки: очередь кадров ESP-NOW, дедуп после ребута, санитизация fw, strtol, `[OK]` по факту
- [x] Релиз v2.0.0: тег, release notes, артефакты gateway/node
- [x] Исправлено двойное масштабирование яркости: `rgb` — базовый цвет, `bri` — яркость, масштабирует прошивка
- [x] `SerialLink`: DTR/RTS reset при открытии и отпускание линий при закрытии (CH343)

## В работе

- [x] Qt-оболочка (PySide6): окно + 3 вкладки, тема, serial-мост, порт/baud, названия лент
- [ ] Перенос голоса и анимаций (fade/cycle/motion) в Qt
- [ ] STA-режим шлюза (APSTA) для доступа к веб-мастеру с ПК по LAN

## Прошивка: мастер + узлы (ESP-NOW)

- [x] Каркас: `src/config.h`, `common.h`, `proto/frame.*` (CRC16), `net/espnow_link.*`, `net/registry.*`, `main.cpp`
- [x] `proto/serial_proto.*` — разбор команд и `[STATUS]`/JSON (с регрессией по префиксам, правится)
- [x] `led/lednetwf.*` — BLE-драйвер лент
- [x] Сборка `pio run -e gateway/-e node` без ошибок (Flash 15.8%/19.2%)
- [x] Прикладной ACK + 3 ретрая по 80 мс, дедуп по seq
- [x] **Автопоиск плат: ESP сама находит узлы и подключается**
  - [x] Мастер раз в 1.5 с рассылает broadcast `HELLO`
  - [x] Узел отвечает `HELLO_ACK`: MAC, fw, число лент
  - [x] Мастер сам ведёт таблицу узлов и выдаёт `node_id`
  - [x] Таблица узлов: `last_seen`, RSSI, online/offline
  - [x] Автопереподключение по таймауту 6 с
  - [ ] Статический fallback: MAC-адреса из NVS, если автопоиск выключен
  - [x] Показ узлов в веб-интерфейсе мастера (online, RSSI, прошивка)
- [x] Трансляция команд: `node:<id>` в USB-протоколе, агрегированный `[STATUS]` по всем лентам
- [x] Семантика префикса: `2 rgb` адресует узел и обе его ленты; явная лента — `node <id> <strip>`
- [ ] NVS-конфиг узла: `node_id`, `strip_mac`, канал, LMK
- [ ] Шифрование ESP-NOW: PMK + LMK из общего ключа
- [x] Веб-мастер: SoftAP (WPA2), HTTP, страница управления, токен на `/api/cmd`
- [ ] WebSocket `/ws` для push-обновлений (сейчас polling 1 Гц)
- [ ] OTA узлов через Wi-Fi мастера (HTTP Update)

## CSI-детекция движения (ОТЛОЖЕНО)

- [x] ~~Интеграция CSI~~ — отложено по решению пользователя
- [x] Платы COM5/COM6 остаются как есть, дампы в `backups/`

## Прочее

- [x] Баг UX: фраза «затухание…» игнорируется гейтом
- [x] ~~`errors=ignore` при чтении serial~~ — в новом `link.py` декодирование `errors="replace"`; баг остался только в legacy `led_hub.py`
- [x] ~~`time.sleep` в baud-negotiation~~ — в новом `link.py` ожидание по дедлайну; legacy не трогаем
- [ ] PyInstaller spec под пакет `ledhub` и PySide6
- [x] `requirements.txt`: + PySide6, pytest
