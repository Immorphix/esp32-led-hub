# LED Hub — список дел

## Готово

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
- [x] BLE-статус по лентам (`WireStrip.ble`), бейджи `BLE`/`нет BLE` и `BLE: N/2` на странице
- [x] Проверен failover: выключение узла-держателя BLE → резерв подхватывает за ~11 с
- [x] Qt MVP: `python -m ledhub`, 3 вкладки, serial-мост, DTR/RTS, порт/baud, названия лент
- [x] Фикс двойного масштабирования: `rgb` базовый + `bri`, масштабирует прошивка
- [x] Релиз v2.0.0 (тег `eca49f7`, release notes, zip gateway/node)
- [x] README переписан под 2.0 (прошивка, provision, set_wifi, поиск IP, веб)

## Ближайшее (P2 + протокол)

- [ ] P2-фиксы ревью:
  - [ ] `wifi off`: `WiFi.disconnect(true, true)` + `WiFi.mode(WIFI_AP)`
  - [ ] общий `startSta()`: `WiFi.disconnect()` перед `begin`, только при обоих непустых
  - [ ] node `setupRadio`: `persistent(false)`, `setAutoReconnect(false)`, сброс старых STA-кредов
  - [ ] проверять `esp_err_t` от `esp_wifi_set_channel()` в скане
  - [ ] `set_wifi.py`: читать до `connected`/`ERR`, проверять `saved`
- [ ] Поднять `PROTO_VERSION` до 2 (статус 14→16 байт), перепрошить все платы
- [ ] README: раздел «Дубли узлов и BLE-арбитраж» + ограничение NVS-пароля
- [ ] Обновить `main`, push, при желании выпустить v2.1.0

## Qt-приложение

- [x] MVP: окно, 3 вкладки, тема, serial-мост
- [ ] Голос (Vosk worker, кнопка микрофона, статусы)
- [ ] Анимации fade/cycle/motion в Qt (QTimer)
- [ ] Скрытие/пометка standby-узла (`BLE 0/2`)
- [ ] PyInstaller spec под `ledhub` + PySide6
- [ ] Убрать legacy Tk `led_hub.py` после паритета

## Веб и прошивка

- [x] HTTP-мастер, страница, `/api/state`, `/api/cmd`, токен
- [ ] WebSocket `/ws` (сейчас polling 1 Гц)
- [ ] OTA узлов через Wi-Fi шлюза
- [ ] Шифрование ESP-NOW (PMK+LMK)
- [ ] Статический MAC fallback из NVS
- [ ] `mac clear N` и настройка MAC лент в UI
- [ ] Режим «один узел»/скрытие offline-карточек
- [ ] (Опционально) проверка смены канала роутера 11 → 6 → назад

## Дубли узлов и BLE

- Два узла знают одни и те же две ленты. BLE держит только один; второй —
  горячий резерв (`ESP-NOW online`, `BLE 0/2`).
- Сейчас активен node 2 (`BLE 2/2`), node 1 — standby; при выключении node 2
  node 1 подхватывает за ~11 с; при возврате BLE не отбирается.
- Команды узлу без BLE меняют только логическое состояние; физические ленты
  слушают активный узел. На странице смотреть `BLE: N/2`.
- Если ленты появятся в разных комнатах — разнести MAC по узлам
  (`mac 1 <mac>` / `mac 2 <mac>`; нужен `mac clear N`).

## Тесты и инфра

- [x] `pytest`: 131 passed
- [x] `tools/provision.py` (CH343 reset, nodeid, nodes)
- [x] `tools/set_wifi.py` (скрытый ввод пароля)
- [x] README, HANDOFF, RELEASE_NOTES v2.0.0
- [ ] `free-llm service install` (автозапуск роутера, по желанию)
- [ ] Полный перенос калькуляторов oh-my-embedded на V2 (опционально)
