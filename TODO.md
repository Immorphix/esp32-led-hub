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

## В работе

- [ ] `ledhub/hardware/link.py` — serial-поток, detect_board, baud-negotiation, события
- [ ] Qt-оболочка (PySide6): окно + 3 вкладки, тема из инвентаря цветов
- [ ] Перенос сценариев и анимаций в приложение (без Tk)

## Прошивка: мастер + узлы (ESP-NOW)

- [x] Каркас: `src/config.h`, `common.h`, `proto/frame.*` (CRC16), `net/espnow_link.*`, `net/registry.*`, `main.cpp`
- [x] `proto/serial_proto.*` — разбор команд и `[STATUS]`/JSON (с регрессией по префиксам, правится)
- [ ] `led/lednetwf.*` — BLE-драйвер лент (в работе)
- [ ] Сборка `pio run -e gateway/-e node` без ошибок
- [ ] Прикладной ACK + 2-3 ретрая с backoff, дедуп по seq
- [ ] **Автопоиск плат: ESP сама находит узлы и подключается**
  - [ ] Мастер раз в 1-2 с рассылает broadcast `HELLO` (версия протокола, роль, канал)
  - [ ] Узел отвечает `HELLO_ACK`: MAC, fw, число лент, свободная RAM, uptime
  - [ ] Мастер сам добавляет пира в таблицу ESP-NOW и выдаёт `node_id` (если ещё нет)
  - [ ] Таблица узлов: `last_seen`, RSSI, online/offline, счётчик пропусков
  - [ ] Автопереподключение: узел перестал отвечать 3 цикла -> offline, при возврате `HELLO_ACK` -> снова online
  - [ ] Статический fallback: MAC-адреса из NVS, если автопоиск выключен
  - [ ] Показ узлов в веб-интерфейсе мастера (online, RSSI, прошивка)
- [ ] Трансляция команд: `node:<id>` в USB-протоколе, агрегированный `[STATUS]` по всем лентам
- [ ] NVS-конфиг узла: `node_id`, `strip_mac`, канал, LMK
- [ ] Шифрование ESP-NOW: PMK + LMK из общего ключа
- [ ] Веб-мастер: SoftAP (WPA2), HTTP + WebSocket, страница управления, токен на WS
- [ ] OTA узлов через Wi-Fi мастера (HTTP Update)

## CSI-детекция движения (ОТЛОЖЕНО)

- [x] ~~Интеграция CSI~~ — отложено по решению пользователя
- [x] Платы COM5/COM6 остаются как есть, дампы в `backups/`

## Прочее

- [ ] Баг UX: фраза «затухание…» игнорируется гейтом (нет корня `затухан` в `GATE_ROOTS`)
- [ ] Проверить `errors=ignore` при чтении serial — молча теряет байты
- [ ] Убрать `time.sleep` из baud-negotiation (ждать событие)
- [ ] PyInstaller spec под пакет `ledhub` и PySide6
- [ ] `requirements.txt`: + PySide6, pytest
