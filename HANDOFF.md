# LED Hub — handoff (2026-12-30: релиз 2.8.0 — рефакторинг прошивки, all-in-one, авто-добавление устройств)

Этот файл — точка входа для нового чата. Сначала прочитать его и `TODO.md`,
затем `git log --oneline -8 && git status --short`.

## Важно перед любыми действиями

- **Не открывать COM(N) без необходимости.** pyserial при открытии дёргает
  DTR→GPIO0 и может оставить ESP в DOWNLOAD. Рабочая последовательность:
  `dtr=False`, импульс `rts=True/False`, при закрытии оставить
  `dtr=False, rts=False`.
- Пример адреса шлюза в домашней сети: **<IP-шлюза>** (DHCP; у вас будет свой).
- После прошивки/сброса узлы возвращаются ~4–11 с: теряют HELLO, сканируют каналы.

## Железо и сеть

- 3× ESP32-S3 (QFN56 v0.2), 16 МБ flash, 8 МБ PSRAM, CH343 (VID 1A86 / PID 55D3).
- **COM(N) — gateway**, MAC `AA:BB:CC:DD:EE:FF`.
- **COM(N) — node 1**, MAC `11:22:33:44:55:66`.
- **COM(N) — node 2**, MAC `AA:BB:CC:DD:EE:FF` (пример; у вас будут другие).
- Локальный стенд: gateway + два узла, две физические BLE-ленты LEDnetWF.
  **Оба узла знают одни и те же MAC лент.** Каждая лента держит одно BLE-
  подключение, поэтому её обслуживает ровно один узел; узлы делят ленты
  (`2/0`, `1/1`, `0/2`). При выключении узла его ленты подхватывает второй
  за ~11 с; при возврате BLE не отбирается. Команда конкретному узлу
  действует только на его ленты, `on`/`rgb`/`bri` без номера — на все.
  На странице бейджи `BLE`/`нет BLE` и строка `BLE: N/4`.
- Ваш роутер 2,4 ГГц, SSID `<SSID>`, WPA2/WPA2-WPA3 (ESP32 не умеет 5 ГГц).
  SSID и пароль вводятся локально; пароль не пишется в чат/логи.
- SoftAP: `LED-Hub` / пароль из NVS `ap_pass` / `192.168.4.1`. Пароль AP и токен веб-API генерируются при первом старте шлюза, печатаются в serial (`[AP] password=...`, `[WEB] token=...`) и хранятся в NVS; `web` показывает их, `web pass <пароль>` / `web token <токен>` меняют (после `reboot`).

## Как открыть веб-мастер

- Из домашней сети: `http://<IP-шлюза>/` (пример, адрес может смениться; узнайте по `info`/`set_wifi.py --status` или в роутере).
- Через AP: подключиться к `LED-Hub`, открыть `http://192.168.4.1/`.
  В шапке страницы печатается `LAN <ip>` — адрес в домашней сети.
- Найти IP: `info` по serial (`sta_ip=...`), `python tools/set_wifi.py --port COM(N) --status`,
  либо DHCP client list роутера.
- API: `GET /api/state` (JSON, `sta_ip`, `nodes[].strips[].ble`) и `GET /api/cmd` требуют заголовок `X-LEDHub-Token` (токен из NVS `web_token` подставляется в страницу, см. `[WEB] token=...`; query-токен больше не принимается); статус по WebSocket `/ws` (при обрыве — опрос `/api/state` раз в 2 с).

## Прошивка (`firmware/src`)

- **Структура (после рефакторинга 30.12.2026):** `main.cpp` (~210 строк: Arduino `setup/loop`, очередь ESP-NOW, UART-буфер, кнопка, LED); `app/common.*` (общие `g_link/g_registry/g_prefs/g_seq/g_baud/g_espNowKey`, помощники); `gateway/gateway.*` (Wi-Fi AP/STA, web-секреты/маршрутизация/gateway-serial/OTA узлов); `node/node.*` (BLE-ленты, applyLocal, node-serial/OTA, скан каналов); `security/wifi_pass.*` (шифрование Wi-Fi пароля в NVS); `proto/frame.*`, `proto/serial_proto.*` (чистый парсер), `proto/status_json.*`; `net/espnow_link.*`, `net/registry.*` (без Arduino, `nowMs` параметром); `led/lednetwf.*`, `web/web_server.*`. Подробнее — `docs/ARCHITECTURE.md`, протоколы — `docs/PROTOCOL.md`.
- **Host-тесты прошивки:** `firmware/test/` (Unity, `pio test -e native`, **91 тест** в 5 сьютах: `test_host` — frame/CRC, serial parser, status_json, registry; `test_ota` — OTA-отправитель/приёмник; `test_wifi_pass` — шифрование пароля; `test_web_query` — разбор `/api/cmd`; `test_lednetwf` — пакеты/checksum/MAC). Чистые модули: `ota/*`, `security/wifi_pass_core.*`, `web/web_query.*`, `led/lednetwf_proto.*`; заглушка транспорта `net/espnow_link_stub.cpp` (только `UNIT_TEST`). Нужен системный g++ (WSL/Ubuntu/CI; на Windows — MSYS2). В CI job `firmware`: native-тесты + сборка `gateway`, `node`, `allinone` (кэш `~/.platformio`).
- **All-in-one (`ROLE_ALLINONE`, env `allinone`):** одна плата ESP32-S3 = шлюз (Wi-Fi AP/STA, веб, ESP-NOW, OTA) + локальный узел с BLE-лентами (`node_id` из NVS, по умолчанию 1; синтетический MAC `02:4C:45:44:48:55` в registry; `nodeLocal*` API в `node.cpp`, маршрутизация в `gateway.cpp`, self-OTA через `NodeOtaReceiver`). Подробнее — `docs/ARCHITECTURE.md` и `docs/PROTOCOL.md` §7. **Живой тест (COM5, 2.8.0, 30.12.2026) пройден:** Wi-Fi AP+STA + BLE 2/4 + ESP-NOW (COM7 node 2.7.2 виден как node 2) + веб `/api/state`/`/api/cmd` + self-OTA (перезагрузка, NVS/ленты сохранились) + управление локальными BLE-лентами. На COM7 MAC'и лент очищены (`mac clear 1/2`), чтобы COM5 владел лентами; вернуть при необходимости: `mac 1 e4:98:bb:79:65:17`, `mac 2 e4:98:bb:3d:af:aa` (после остановки BLE на COM5).
- PlatformIO pioarduino `61.04.00` (Arduino core 4.0.0 / IDF 6.1), NimBLE 2.6,
  `partitions_16mb.csv`; env `gateway` (USB+SoftAP+ESP-NOW+HTTP, без BLE),
  `node` (BLE-ленты+ESP-NOW, без web) и `allinone` (всё вместе); общие настройки ESP32 — в каждом env, чтобы `[env:native]` их не наследовал.
- Сборка 2.7.2: gateway и node собираются PlatformIO (pioarduino 61.04.00); на железе (2.5.10) проверены OTA узла и возврат ONLINE после перезагрузки. 2026-12-22 платы прошиты по USB на 2.7.2: COM5 — gateway (MAC `3C:0F:02:D6:6E:24`), COM7 — node 1 (MAC `1C:DB:D4:78:F3:64`); NVS, Wi-Fi и node id=1 сохранены.
- AP шлюза: `ensureAp()` сверяет фактический `WiFi.softAPSSID()` с `WEB_AP_SSID`; исправлено, что после `WiFi.mode(WIFI_AP_STA)` мог остаться стандартный `ESP_XXXXXX` вместо `LED-Hub`.
- STA: `WiFi.mode(WIFI_AP_STA)`, `WiFi.begin` из NVS; узлы при потере мастера
  >6 с сканируют каналы 1..11 по 500 мс (world-safe country `"01"`) и находят
  шлюз.
- Команды: `wifi ssid <ssid>`, `wifi pass <pass>`, `wifi off`, `wifi` (статус);
  только на gateway. `sta_ip` в `/api/state` и на странице.
- `PROTO_VERSION 4`, `STRIP_COUNT 4`; `WireStrip` = 12 байт
  (power/bri/rgb/`ble`/MAC ленты), `StatusPayload` = 52 байта. JSON отдаёт
  `ble` и `bleMac` на каждую из 4 лент узла;
  страница показывает `BLE 2/2` и бейджи.
- BLE-скан: gateway `scan` → команда `CmdKind::Scan` всем online-узлам;
  узел отдаёт найденные LEDnetWF кадрами `MsgType::BleDevice`
  (`[FOUND] device <mac> <rssi> <name>`); MAC для UI разворачивается из LE.
- MAC ленты: `node <id> mac <1..4> <mac>` → `MsgType::SetStripMac`;
  `node <id> mac clear <1..4>` пишет `00:00:...`; `mac show` печатает кэш.
- NimBLE host: `include/nim_override.h` через `-include`/`-Iinclude` поднимает
  `CONFIG_BT_NIMBLE_MAX_CONNECTIONS` с 3 до 4 (sdkconfig.h перетёр бы `-D`).
  В boot-логе узла: `[BLE] strips=4, NimBLE max connections=4`.
- ESP-NOW: кадры из callback складываются в очередь и разбираются в `loop()`;
  ACK + 3 ретрая по 80 мс; дедуп seq; `fw` санитизируется; JSON 6 КБ.
- Шифрование ESP-NOW (PMK+LMK) — опционально: ключ 16 байт (32 hex) хранится в NVS `espnow_key`; на шлюзе `espnow key gen`, на узлах `espnow key <32hex>`, применяется после `reboot`; broadcast `HELLO` без шифрования, unicast (`Command`/`Status`/`Ack`/`HelloAck`) — `encrypt=true` с `lmk`; `espnow key clear` выключает. При отсутствии/ошибке PMK выводится `[ESPNOW] WARNING: encryption disabled`. Узел принимает кадры только от известного MAC мастера (до знакомства — только `Hello`), шлюз игнорирует `Status`/`BleDevice` от неизвестных MAC; broadcast `Hello` остаётся открытым (ограничение ESP-NOW).
- Статический MAC узлов: при online узле шлюз пишет `node_mac_<id>` в NVS (только при смене MAC); при старте `g_registry.addKnown` поднимает их offline, live-кадры переводят в online.
- Веб-мастер: `esp_http_server`, `/`, `/api/state`, `/api/cmd` с токеном,
  WebSocket `/ws` для статуса (fallback — polling `/api/state` раз в 2 с).
- OTA узлов: HTTP POST `/api/ota` (сырой .bin в SPIFFS `/node.ota`, до 3.5 МБ) и POST `/api/ota/start?node=N`, токен в заголовке `X-LEDHub-Token`; шлюз шлёт по ESP-NOW `OtaBegin` (36 байт: размер + SHA-256)/`OtaData`(64 Б)/`OtaEnd` с `OtaAck` (stop-and-wait, 500 мс × 5 ретраев); узел пишет через `esp_ota_begin/write/end`, проверяет размер и SHA-256 (только принятые `OtaData`), при ошибке `OtaAck` статус 6 и `esp_ota_abort`, затем `esp_ota_set_boot_partition`, перезагружается через 1500 мс (окно для повторного ACK `OtaEnd`); повтор потерянного ACK идемпотентен. Новый узел требует новый шлюз (обновлять шлюз первым).
- **Провижининг:** `python tools/provision.py --node COM(N)=1 --node COM(N)=2 --gateway COM(N)`.
- **Wi-Fi:** `python tools/set_wifi.py --port COM(N) --ssid <SSID>` (пароль вводится
  скрыто; `--status`, `--off`). Пароль Wi-Fi хранится в NVS зашифрованным (`wifi_pass_enc`: SHA-256-CTR + тег, ключ из MAC платы), старый открытый `wifi_pass` мигрирует при первом старте; это защита от простого дампа NVS, не полноценное flash/NVS-шифрование.

### Грабли прошивки (Windows)

- `pio run -t upload` на 460800 зависает; прошивать esptool напрямую на 115200.
- esptool печатает Unicode-прогресс: нужны `PYTHONIOENCODING=utf-8` и UTF-8
  консоль, иначе `UnicodeEncodeError`.
- pyserial/DTR: см. «Важно перед любыми действиями».

## Прошивка: статус и остатки

- P1/P2 ревью закрыты: парсер `wifi` не эхоит пароль, `wifi off` и `startSta`
  устойчивы, `set_wifi.py` ждёт `saved`/`connected`, канал проверяется по `esp_err_t`.
- OTA узлов и статический MAC fallback проверены на железе (2.5.10):
  два полных OTA-прогона, переключение `ota_0`/`ota_1`, возврат ONLINE.
- **P3 закрыт в исходниках:** пробелы в SSID/пароле сохраняются (`firmware/src/proto/serial_proto.cpp` — один пробел-разделитель, значение как есть; `tools/set_wifi.py`; тесты `tests/test_set_wifi.py`); сборка gateway/node проверена. Платы на стенде прошиты старой сборкой 2.7.2 — изменения уедут при следующей прошивке. NVS-пароль Wi-Fi шифруется (`wifi_pass_enc`), но это обфускация, не полноценное flash-шифрование.
- **Не проверялось на живом железе:** 4 одновременные BLE-ленты (на стенде две),
  шифрованный ESP-NOW (`espnow key`), смена канала роутера 11 → 6 → назад.

## Python и Qt

- `ledhub/` — config, voice/nlu, voice/recognition, hardware/protocol, ports,
  link, domain/strips, domain/scenes, domain/animations, ui/theme, app.
- `SerialLink`: probe, baud 921600, DTR/RTS reset при открытии и отпускание
  при закрытии; проверено на COM(N). Проба ждёт `[STATUS]`/`[READY]` до 2 с
  (шлюз с Wi-Fi грузится дольше), статусы различают «занят другим
  приложением», «плата не ответила» и «недоступен».
- `ledhub/__main__.py` держит `QLockFile`: второй экземпляр показывает
  предупреждение и выходит, чтобы два процесса не сбрасывали плату на COM(N).
- **Настольное приложение:** `cd <путь-к-репозиторию> && python -m ledhub`. PySide6:
  3 вкладки, serial-мост, порт/baud, названия лент, ночной сценарий.
  Offscreen-smoke и реальный COM(N) проходят.
- **Голос (Vosk):** `voice/recognition.py` — daemon-поток, PyAudio 16 кГц,
  stable partial ≥1 с, dedupe final; `ui/qt/voice_service.py` — сигналы в GUI;
  в «Управлении» кнопка микрофона, статус и последняя фраза. Модель ищется по
  `LEDHUB_VOSK_MODEL` или скачивается приложением в `%LOCALAPPDATA%\LEDHub\models`
  (в репозитории модели нет; в релизе — отдельный архив).
- **Анимации:** `domain/animations.py` (fade/cycle/motion, 10 fps),
  `ui/qt/animation_controller.py` на QTimer; кнопки «Затухание/Перелив/Стоп»
  и «Тест движения» в «Сценариях». Ручная команда/кнопка платы отменяет
  анимацию; ночной режим не вмешивается, пока анимация активна.
- **Сценарии:** `config.py` — `ScenarioStep`/`UserScenario`/`custom_scenarios` (ключ после `scenarios`, старые night/motion совместимы); `domain/scenario_player.py` — генератор кадров 10 Гц (`total_duration`, `scenario_frames`, автовключение питания, переходы/пауза/мигание/повторы); `domain/targets.py` — общий `resolve_targets` для целей `all`/`mac:`/`node:N:S` (только `node_online`); `AnimationController.start_scenario` — дедупликация кадров, `dry_run`, сигнал `progress`; UI: `scenario_editor.py` (`TargetPicker`, `StepCard`, `ScenarioEditor` с таймлайном/прогрессом/шагами), `scenario_wizard.py` (мастер), `scenarios_tab.py` (список встроенных/пользовательских, редактор, сохранение/копирование/удаление); `main_window.py` подключает запуск/стоп/прогресс и спрашивает при закрытии с несохранёнными правками. Встроенные Night/PIR — в общем списке: в формах `TargetPicker` с реальными лентами (`targets`: `all`/`mac:<mac>`/`node:<N>:<S>`), пустое `targets=()` оставлено легаси-режимом по старому `target`. PIR в явном режиме применяет общий профиль `s1_fade`/`s1_color` ко всем выбранным лентам; `s2_*` сохраняются в конфиге для старых настроек. Ночной режим шлёт `node N S on/bri/rgb` через `set_*` и обновляет состояние слотов.
- **Устройства:** список реальных лент из `status json` (ONLINE, MAC ленты,
  узел, слот, имя), BLE-скан `[FOUND]`, привязка/очистка MAC, имена по MAC
  (`config.ble_names`), кнопка «Добавить устройство» (выбор из выпадающего списка
  «Активные устройства» автоматически пишет MAC в первый свободный слот) и кнопка
  «Управлять». «Управление» показывает те же
  ленты, цель — «все» или конкретная лента; команды идут `node N S …`.
  Выбранная лента хранится по MAC (`config.target_mac`).
- **Трей:** окно сворачивается в системный трей (иконка-кольцо), меню
  «Открыть»/«Выход», двойной клик возвращает окно; в offscreen не создаётся.
- **PyInstaller:** `run_ledhub.py` + `LED_Hub.spec` (onedir, PySide6, Vosk
  DLL), `build_exe.bat`; модель внешняя. Тесты — **709 зелёных** (pytest),
  включая offscreen Qt, вкладку устройств, трей, блокировку второго экземпляра,
  выбор реальных лент для встроенных Night/PIR и пробелы в SSID/пароле;
  плюс **91 host-тест прошивки** (`pio test -e native`).
  В `.github/workflows/ci.yml`: job `pytest` (windows-latest / Python 3.12) и job `firmware`
  (ubuntu-latest: native-тесты, сборка gateway/node).
- **Голос/все ленты:** при известных слотах `set_power/set_color/set_brightness`
  с целью 0 шлют одну broadcast-команду (`on`/`off`, `rgb R G B`, `bri N`) вместо
  послотных `node N S …`; локальные состояния всех слотов обновляются. Шлюз
  рассылает broadcast всем online-узлам, узел применяет ко всем лентам.
  Без слотов (легаси-подключение к узлу) поведение прежнее: `1 …`, `2 …`.
- Legacy Tk-клиент перенесён в `tests/legacy_led_hub.py` и используется
  только characterization-тестами; приложение его не импортирует.
  Голос проверен вживую («включи свет», «затухни через 5 секунд», «перелив»).

## Git / релиз

- Релиз — это оформленная версия для пользователей, а не каждый коммит: после значительных изменений Qwen4 отдельно оценивает необходимость релиза и не оставляет расхождение «версия в main выше последнего релиза» без объяснения.
- Релиз 2.7.2 включает накопленные после v2.7.1 исправления надёжности и безопасности: пауза в простое SerialLink, symlink-защита zip, серверный буфер WebSocket-статуса, отложенное сохранение яркости в NVS, проверка свободного места SPIFFS перед OTA, защита VoiceService.stop от второго worker, полная отдача веб-страницы чанками и WebSocket-рассылка через `httpd_get_client_list`, проверка фактического `softAPSSID` в `ensureAp`, атомарный конфиг с `.bak`, веб-токен в заголовке `X-LEDHub-Token` с constant-time проверкой, SHA-256 OTA, фильтр источника ESP-NOW и предупреждение о выключенном PMK, шифрование Wi-Fi пароля в NVS. Qwen оценил изменения и рекомендовал выпустить 2.7.2; релиз опубликован.
- **v2.8.0** — текущий релиз (тег `v2.8.0`): рефакторинг прошивки на модули + host-тесты (91 тест, 5 сьютов); режим **all-in-one** (`ROLE_ALLINONE`, env `allinone`: шлюз + локальный узел BLE-лент на одной плате, self-OTA, пониженный BLE-скан duty cycle) — экспериментально, на живой плате не проверялся; кнопка «Добавить устройство» в приложении (выбор из списка активных BLE-устройств автоматически пишет MAC в первый свободный слот); P3 (пробелы в SSID/пароле); голосовые команды «все ленты» одной broadcast-командой; CI для pytest и сборки прошивок (`gateway`, `node`, `allinone`); протокольный манифест. Ассеты: `ledhub-2.8.0-windows-x64.zip`, `ledhub-2.8.0-gateway.zip`, `ledhub-2.8.0-node.zip`, `ledhub-2.8.0-allinone.zip`, `vosk-model-small-ru-0.22.zip`.
- **main** — **2.8.0** (`PROTO_VERSION 4`): 4 ленты на узел, WebSocket
  `/ws`, опциональное шифрование ESP-NOW, статический MAC fallback из NVS,
  OTA узлов через Wi-Fi шлюза, вкладка «Сценарии» с кастомными сценариями и
  выбор реальных лент для встроенных Night/PIR; старые конфиги Night/PIR
  работают по прежнему `target`. Стенд: COM5 прошит **allinone 2.8.0** (local node 1, BLE 2/4, Wi-Fi STA 192.168.0.226), COM7 — node 2.7.2 (внешний node 2, MAC'и лент очищены; ленты теперь у COM5).
- **v2.7.2** — предыдущий релиз (тег `v2.7.2`), ассеты `ledhub-2.7.2-windows-x64.zip`, `ledhub-2.7.2-gateway.zip`, `ledhub-2.7.2-node.zip` и `vosk-model-small-ru-0.22.zip`; security-аудит: OTA SHA-256, фильтр ESP-NOW, веб-токен в заголовке `X-LEDHub-Token` (query больше не принимается), шифрование Wi-Fi пароля в NVS, атомарный конфиг с `.bak`.
- История прошлых релизов (v2.7.1, v2.7.0, v2.6.0, v2.2.0, v2.1.0, v2.0.0) и архив выполненных задач — `docs/HISTORY.md`.
- `README.md` — под 2.8.0: прошивка, provision, set_wifi, поиск IP,
  веб-мастер (WebSocket `/ws`, OTA, ESP-NOW и NVS-секреты), дубли/BLE-арбитраж,
  Qt-голос/анимации/устройства, сценарии и сборка `.exe`.

## Следующие шаги (порядок)

1. Живой тест: 4 BLE-ленты (нужен стенд с 4 лентами) и шифрованный ESP-NOW.
2. Проверить встроенные Night/PIR на живом стенде: выбор реальных лент в UI
   и сохранение/загрузка старых конфигов (платы уже прошиты 2.7.2).
3. (Опционально) проверить смену канала роутера: 11 → 6 → узлы должны
   пересканировать и вернуться; вернуть Auto. Живой `wifi off` — только
   когда пароль Wi-Fi под рукой (команда стирает сохранённую сеть).
4. Подпись Windows exe: подать заявку в SignPath Foundation, настроить GitHub App/secrets/vars по `docs/SIGNING.md`, затем запускать workflow `Sign Windows release` для следующих релизов.
5. Прошить платы следующей сборкой (в исходниках уже P3: пробелы в SSID/пароле; сборка gateway/node проверена PlatformIO) и проверить на живой плате SSID/пароль с пробелом.

## Правила работы

- Локальный qwen (`local-editor`/`local-reader`/`local-shell`) — **строго один
  запрос одновременно**; маленькие правки — `local-editor`, чтение —
  `local-reader`, команды — `local-shell`.
- Облачные бесплатные (`explore`/`general`, `opencode-go/subq-savant-1.4-free`,
  `free-llm/auto*`) — для параллельного чтения/поиска; квоты free-llm общие,
  1–2 задачи за раз.
- Архитектура, дизайн, приёмка — на главном агенте.
- Кириллица: UTF-8 консоль, файлы читать `read`, не `Get-Content`.
- Файлы ≤80 КБ читать целиком, больше — кусками.
- GUI запускает пользователь сам; агент — offscreen smoke.
- После любых значительных изменений Qwen4 оценивает, нужен ли новый релиз: проверяет, накопились ли пользовательские изменения/исправления, прошли ли тесты и сборки, и предлагает вариант «выпускать / не выпускать». Если релиз нужен — готовит тег, `make_release.py`, `verify_release.py`, GitHub Release с ассетами и описанием (публикация — после подтверждения пользователя).
