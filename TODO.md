# LED Hub — список дел

## Готово

Архив выполненных задач и релизов: [docs/HISTORY.md](docs/HISTORY.md).

## Firmware-рефакторинг (30.12.2026)

- [x] `proto/status_json.*` вынесен из `serial_proto.cpp`; `serial_proto` и `frame` — чистые C++ без Arduino/ESP-NOW зависимостей
- [x] `net/registry.*` отвязан от Arduino (`nowMs` параметром, `EspNowLink` вперёд-объявлен)
- [x] `main.cpp` распилен (~210 строк): `app/common.*`, `gateway/gateway.*`, `node/node.*`, `security/wifi_pass.*`
- [x] PlatformIO: роли собираются фильтрами каталогов (`gateway` без `led/`, `node/`; `node` без `web/`, `gateway/`); общие настройки ESP32 вынесены из `[env]`
- [x] Host-тесты прошивки: `firmware/test/test_host/` (22 Unity-теста: frame/CRC, serial parser, status_json, registry), `[env:native]` → `pio test -e native`
- [x] CI: job `firmware` на ubuntu-latest — `pio test -e native` + `pio run -e gateway` + `pio run -e node`, кэш `~/.platformio`
- [x] Документация: `docs/PROTOCOL.md`, `docs/ARCHITECTURE.md`, `docs/HISTORY.md`
- [x] Host-тесты OTA state machine: чистая логика вынесена в `ota/gateway_ota.*` (OtaBlockSource/OtaTransport, ретраи/ACK/прогресс) и `ota/node_ota.*` (NodeOtaBackend: seq/дубликаты/hash/reboot-window), 14 тестов в `firmware/test/test_ota/`
- [x] Host-тесты `security/wifi_pass`: формат/крипто вынесены в `security/wifi_pass_core.*` с инъекцией Platform (MAC/random/SHA-256), Arduino-обёртка `wifi_pass.cpp` сохранена; 20 тестов в `firmware/test/test_wifi_pass/`
- [x] Host-тесты `lednetwf`: пакеты/checksum/MAC вынесены в `led/lednetwf_proto.*`; тесты в `firmware/test/test_lednetwf/`
- [x] Протокольный манифест/генератор констант: `tools/gen_protocol_manifest.py` → `docs/protocol_manifest.json` (FW_VERSION, PROTO_VERSION, STRIP_COUNT, лимит узлов, размеры кадра/payload, enum'ы), тест `tests/test_protocol_manifest.py` ловит рассинхрон, `static_assert(sizeof(CommandPayload)==7)` в `frame.h`
- [x] Web API: разбор query `/api/cmd` вынесен в `web/web_query.*` (`parse_cmd_query`, `parse_long`), `web_server.cpp` использует его; тесты в `firmware/test/test_web_query/`
- [x] All-in-one прошивка (`ROLE_ALLINONE`, env `allinone`): одна плата ESP32-S3 = шлюз (Wi-Fi AP/STA, веб, ESP-NOW) + локальный узел (BLE-ленты, `nodeLocal*` API); локальный узел в registry с синтетическим MAC, маршрутизация `node <id>`/локальные слоты, `scan`/`mac`/`nodeid`/`baud` локально; self-OTA через `NodeOtaReceiver` из `/node.ota`; кнопка/LED локальные; сборка `pio run -e allinone` — SUCCESS
- [x] Базовый живой тест all-in-one (COM5, 2.8.0, 30.12.2026): прошивка/загрузка, Wi-Fi AP+STA (hata → 192.168.0.226, ch 11) + NimBLE 4 conn + ESP-NOW одновременно; локальный узел id=1 (BLE 2/4, MAC `e4:98:bb:79:65:17`, `e4:98:bb:3d:af:aa`; reconnect после сброса ~20 с из-за сниженного BLE-скана), внешний узел COM7 виден как node 2; `/api/state`/`/api/cmd` (local RGB/bri/on, 403 без токена), self-OTA `/api/ota` + `/api/ota/start?node=1` (1.35 МБ, перезагрузка, Wi-Fi/NVS/ленты сохранились), локальные `node 1 1 bri/rgb` через BLE — OK
- [ ] Живой тест остального: 4 BLE-ленты, шифрованный ESP-NOW, смена канала роутера, P3 (SSID/пароль с пробелом)
- [x] Релиз v2.8.0: exe (PyInstaller), ассеты app/gateway/node/allinone/model, verify_release, тег и GitHub Release

## Ближайшее (P2 + протокол)

- [x] P2-фиксы ревью:
  - [x] `wifi off`: `WiFi.disconnect(true, true)` + `WiFi.mode(WIFI_AP)`, SoftAP сохраняется
  - [x] общий `startSta()`: `WiFi.disconnect()` перед `begin`, только при обоих непустых
  - [x] node `setupRadio`: `persistent(false)`, `setAutoReconnect(false)`, очистка STA-кредов в NVS
  - [x] проверять `esp_err_t` от `esp_wifi_set_channel()`; скан 1..11, без livelock
  - [x] `set_wifi.py`: ждёт `ssid saved`/`pass saved`, затем `connected`/`ERR`
- [x] `PROTO_VERSION` 2 (статус 16 байт, `static_assert`), прошиты все платы 2.1.0
- [x] README: раздел «Дубли узлов и BLE-арбитраж» + ограничение NVS-пароля
- [x] Обновить `main`, push, тег `v2.1.0`, GitHub Release с двумя zip
- [x] `PROTO_VERSION 3` / 2.2.0: MAC ленты в статусе, `scan` через шлюз,
  `node N mac S <mac>` / `mac clear`, все три платы прошиты
- [x] Выпустить 2.2.0 (тег, zip, GitHub Release) после живого теста микрофона
- [x] P3 после 2.1: результат `disconnect` в `stopSta`; статусы `begin` в логе
- [x] P3: не тримить пробелы в SSID/пароле (firmware `serial_proto.cpp`: один пробел-разделитель, значение как есть; `tools/set_wifi.py`; тесты `tests/test_set_wifi.py`)
- [ ] Живой тест P3 после прошивки: `wifi ssid`/`wifi pass` с ведущим/хвостовым пробелом (нужна плата и сеть с таким паролем)

## Qt-приложение

- [x] MVP: окно, 3 вкладки, тема, serial-мост
- [x] Голос: Vosk-worker, кнопка микрофона, статусы, stable partial, cooldown
- [x] Анимации fade/cycle/motion в Qt (QTimer) + «Тест движения»
- [x] PyInstaller spec под `ledhub` + PySide6 (`run_ledhub.py`, onedir)
- [x] Вкладка «Устройства»: таблица узлов/лент, BLE-скан, привязка/очистка MAC, имена
- [x] «Ленты везде»: `status json` -> `app.slots`, список реальных лент в
  «Управлении», цель по MAC (`target_mac`), команды `node N S …`,
  кнопка «Управлять» в «Устройствах»
- [x] 2.3.0-dev: `STRIP_COUNT 4` / `PROTO_VERSION 4` (статус 52 байта),
  NimBLE max connections 4 через `include/nim_override.h`; gateway и node 1
  прошиты, Qt показывает 4 слота
- [x] Вкладка «Сценарии»: кастомные сценарии — мастер (название, реальные ленты, длительность, 1..32 шагов, повтор), шаги «Цвет/Яркость/Питание/Пауза/Мигание» с длительностью/переходом, таймлайн и прогресс, предпросмотр `dry_run`/запуск/стоп, копирование/удаление, сохранение в `custom_scenarios`
- [x] Встроенные Night/PIR: выбор реальных лент (`TargetPicker`, `targets` `all`/`mac:`/`node:N:S`), общий профиль PIR, легаси-режим старых конфигов
- [x] (Оптимизация) Голосовые команды: для цели «все ленты» при известных слотах — одна broadcast-команда `on`/`bri`/`rgb` вместо послотных (шлюз рассылает её узлам, узел применяет ко всем лентам)
- [ ] Проверить реальные 4 BLE-ленты на узле (на стенде только две)
- [ ] Прошить второй узел (когда подключён) актуальной сборкой
- [x] Живой тест микрофона с реальной речью (fake backend и offscreen — зелёные)
- [x] Скрытие/пометка standby-узла (`BLE 0/4`) — метка STANDBY и чекбокс «Скрыть offline/standby» в «Устройствах»
- [x] Индикатор трея
- [x] Убрать legacy Tk `led_hub.py` после паритета

## Веб и прошивка

- [x] HTTP-мастер, страница, `/api/state`, `/api/cmd`, токен
- [x] WebSocket `/ws` (статус пушится; при обрыве — fallback на `/api/state` раз в 2 с)
- [x] OTA узлов через Wi-Fi шлюза — /api/ota (SPIFFS /node.ota) + /api/ota/start, ESP-NOW OtaBegin/Data/End/Ack — проверено на железе (2.5.10): 2 прогона, переключение слота, возврат ONLINE
- [x] Шифрование ESP-NOW (PMK+LMK) — ключ в NVS `espnow_key`, команды `espnow key ...`, broadcast HELLO без шифрования, unicast шифруется (живой тест не проводился)
- [x] Статический MAC fallback из NVS — `node_mac_1..8`, restore offline при старте шлюза
- [x] `mac clear N` и настройка MAC лент в UI
- [x] Режим «один узел»/скрытие offline-карточек — фильтр в таблице «Устройства»
- [ ] (Опционально) проверка смены канала роутера 11 → 6 → назад

## Дубли узлов и BLE

- Два узла знают одни и те же две ленты. Каждая лента держит одно
  BLE-подключение; узлы делят ленты (`2/0`, `1/1`, `0/2`). После 2.1.0
  на стенде — `1/2` + `1/2`.
- При выключении узла его ленты подхватывает второй; при возврате BLE
  не отбирается. На странице смотреть `BLE: N/4` и бейджи лент.
- Команды конкретному узлу действуют только на его ленты; `on`/`rgb`/`bri`
  без номера шлюз рассылает всем узлам.
- Если ленты появятся в разных комнатах — разнести MAC по узлам
  (`mac 1 <mac>` / `mac 2 <mac>`; нужен `mac clear N`).

## Тесты и инфра

- [x] `pytest`: 709 passed (включая offscreen Qt, fake Vosk backend, вкладку устройств, сценарии, выбор лент Night/PIR, пробелы в SSID/пароле, синхронность `protocol_manifest.json` и авто-добавление устройства из списка активных)
- [x] Host-тесты прошивки: **91 passed** (`pio test -e native`, 5 сьютов: `test_host` 22, `test_ota` 15, `test_wifi_pass` 20, `test_web_query`, `test_lednetwf`)
- [x] Сборка всех env: `gateway`, `node`, `allinone` — PlatformIO SUCCESS
- [x] GitHub Actions CI (`.github/workflows/ci.yml`): pytest на windows-latest / Python 3.12 + job `firmware` (native-тесты, сборка gateway/node на ubuntu-latest)
- [x] `tools/provision.py` (CH343 reset, nodeid, nodes)
- [x] `tools/set_wifi.py` (скрытый ввод пароля)
- [x] README, HANDOFF, RELEASE_NOTES v2.0.0 / v2.1.0
- [ ] `free-llm service install` (автозапуск роутера, по желанию)
- [ ] Полный перенос калькуляторов oh-my-embedded на V2 (опционально)

## Исправить в следующих версиях (аудит 22.12.2026)

- [x] **OTA без подписи образов** — узел/шлюз принимают любой валидный по формату образ; добавлены SHA-256 образа в `OtaBegin`, проверка размера и хеша на узле (только принятые `OtaData`), ACK статус 6 при ошибке (`firmware/src/main.cpp`, `firmware/src/proto/frame.h`)
- [x] **ESP-NOW: broadcast без шифрования и нет фильтра src MAC** — добавлен фильтр источника: узел принимает только известный MAC мастера (до знакомства — только `Hello`), шлюз игнорирует `Status`/`BleDevice` от неизвестных MAC; broadcast `Hello` остаётся открытым по ограничению ESP-NOW (`firmware/src/main.cpp`, `firmware/src/net/registry.cpp`, `firmware/src/net/espnow_link.cpp`)
- [x] **Веб-токен** — неконстантный `strcmp`, токен в URL query (утечка через логи/историю/Referer), `/api/state` без токена; перейти на constant-time сравнение, заголовок/сессию и закрыть state (`firmware/src/web/web_server.cpp:73`, `:127`, `:352`)
- [x] **Wi-Fi пароль открытым текстом в NVS** — пароль хранится зашифрованным (`wifi_pass_enc`: SHA-256-CTR + тег, ключ из MAC платы), старый `wifi_pass` мигрирует при старте; защита от простого дампа NVS, не полноценное flash/NVS-шифрование (`firmware/src/main.cpp`)
- [x] **Битый JSON конфига → молча defaults без `.bak`** — повреждение при записи необратимо стирает настройки; атомарная запись + резервная копия (`ledhub/config.py`, `tests/test_custom_scenarios_config.py:858-863`)
- [ ] **`STRIP_COUNT=4` при 2 реально проверенных лентах** — путь для 3–4 лент покрыт только тестами (`node 1 3 on`); нужен стенд с 4 BLE-лентами для живой проверки (`firmware/src/config.h`, `tests/test_qt_animations.py:143`)
- [x] **PMK для ESP-NOW опционален** — при отсутствии/ошибке ключа теперь выводится `[ESPNOW] WARNING: encryption disabled (no valid key)`, ключ обнуляется при ошибке `esp_now_set_pmk` (`firmware/src/net/espnow_link.cpp`)
- [ ] (Принятый риск) exe без code-signing → SmartScreen; подготовлены `LED_Hub.spec` с PE-метаданными, `.github/workflows/sign-windows.yml`, `packaging/signpath-artifact-config.xml`, `CODE_SIGNING_POLICY.md`, `LICENSE` (MIT), `docs/SIGNING.md`; осталось одобрение SignPath Foundation и секреты/переменные GitHub
