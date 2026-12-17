# LED Hub — handoff (2026-12-08, после STA/APSTA и BLE-статуса)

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
- API: `GET /api/state` (JSON, `sta_ip`, `nodes[].strips[].ble`),
  `GET /api/cmd?token=...` (токен из NVS `web_token` подставляется в страницу, см. `[WEB] token=...`); статус по WebSocket `/ws` (при обрыве — опрос `/api/state` раз в 2 с).

## Прошивка (`firmware/src`)

- PlatformIO pioarduino `61.04.00` (Arduino core 4.0.0 / IDF 6.1), NimBLE 2.6,
  `partitions_16mb.csv`; env `gateway` (USB+SoftAP+ESP-NOW+HTTP, без BLE) и
  `node` (BLE-ленты+ESP-NOW, без web).
- Сборка 2.3.0-dev: gateway RAM 22.3% / Flash 16.8%, node 17.4% / 19.3%.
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
- Шифрование ESP-NOW (PMK+LMK) — опционально: ключ 16 байт (32 hex) хранится в NVS `espnow_key`; на шлюзе `espnow key gen`, на узлах `espnow key <32hex>`, применяется после `reboot`; broadcast `HELLO` без шифрования, unicast (`Command`/`Status`/`Ack`/`HelloAck`) — `encrypt=true` с `lmk`; `espnow key clear` выключает.
- Статический MAC узлов: при online узле шлюз пишет `node_mac_<id>` в NVS (только при смене MAC); при старте `g_registry.addKnown` поднимает их offline, live-кадры переводят в online.
- Веб-мастер: `esp_http_server`, `/`, `/api/state`, `/api/cmd` с токеном,
  WebSocket `/ws` для статуса (fallback — polling `/api/state` раз в 2 с).
- OTA узлов: HTTP POST `/api/ota?token=...` (сырой .bin в SPIFFS `/node.ota`, до 3.5 МБ) и POST `/api/ota/start?node=N&token=...`; шлюз шлёт по ESP-NOW `OtaBegin`/`OtaData`(64 Б)/`OtaEnd` с `OtaAck` (stop-and-wait, 500 мс × 5 ретраев); узел пишет через `esp_ota_begin/write/end`, `esp_ota_set_boot_partition`, перезагружается через 1500 мс (окно для повторного ACK `OtaEnd`); повтор потерянного ACK идемпотентен.
- **Провижининг:** `python tools/provision.py --node COM(N)=1 --node COM(N)=2 --gateway COM(N)`.
- **Wi-Fi:** `python tools/set_wifi.py --port COM(N) --ssid <SSID>` (пароль вводится
  скрыто; `--status`, `--off`). Пароль Wi-Fi хранится в NVS открытым текстом —
  ограничение.

### Грабли прошивки (Windows)

- `pio run -t upload` на 460800 зависает; прошивать esptool напрямую на 115200.
- esptool печатает Unicode-прогресс: нужны `PYTHONIOENCODING=utf-8` и UTF-8
  консоль, иначе `UnicodeEncodeError`.
- pyserial/DTR: см. «Важно перед любыми действиями».

## Осталось по прошивке (ревью `embedded-review`/`review-hw`)

- **P1 исправлен:** длинный `wifi pass`/ошибка разбора больше не эхоит пароль
  в serial; парсер принимает 64-hex PSK; `wifi status` работает; `ssidfoo`
  не принимается.
- **P2 — сделать:**
  1. `wifi off`: `WiFi.disconnect(true, true)` + `WiFi.mode(WIFI_AP)`.
  2. Общий `startSta()`: `WiFi.disconnect()` перед `WiFi.begin`, подключаться
     только когда SSID и пароль оба непустые.
  3. Node `setupRadio`: `WiFi.persistent(false)`, `setAutoReconnect(false)`,
     сбросить устаревшие STA-креды.
  4. Проверять `esp_err_t` от `esp_wifi_set_channel()` при сканировании.
  5. `set_wifi.py`: читать до `connected`/`ERR`, проверять `ssid saved`/`pass saved`.
- **P3:** NVS-пароль plaintext; при дублях команды на узел без BLE
  меняют только его логическое состояние.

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
  `LEDHUB_VOSK_MODEL`, рядом с exe, в корне репозитория или cwd.
- **Анимации:** `domain/animations.py` (fade/cycle/motion, 10 fps),
  `ui/qt/animation_controller.py` на QTimer; кнопки «Затухание/Перелив/Стоп»
  и «Тест движения» в «Сценариях». Ручная команда/кнопка платы отменяет
  анимацию; ночной режим не вмешивается, пока анимация активна.
- **Устройства:** список реальных лент из `status json` (ONLINE, MAC ленты,
  узел, слот, имя), BLE-скан `[FOUND]`, привязка/очистка MAC, имена по MAC
  (`config.ble_names`) и кнопка «Управлять». «Управление» показывает те же
  ленты, цель — «все» или конкретная лента; команды идут `node N S …`.
  Выбранная лента хранится по MAC (`config.target_mac`).
- **Трей:** окно сворачивается в системный трей (иконка-кольцо), меню
  «Открыть»/«Выход», двойной клик возвращает окно; в offscreen не создаётся.
- **PyInstaller:** `run_ledhub.py` + `LED_Hub.spec` (onedir, PySide6, Vosk
  DLL), `build_exe.bat`; модель внешняя. Тесты — **168 зелёных**, включая
  offscreen Qt, вкладку устройств, трей и блокировку второго экземпляра.
- Legacy Tk-клиент перенесён в `tests/legacy_led_hub.py` и используется
  только characterization-тестами; приложение его не импортирует.
  Голос проверен вживую («включи свет», «затухни через 5 секунд», «перелив»).

## Git / релиз

- **main** — Qt-голос, анимации, PyInstaller, устройства, трей, прошивка
  2.4.x (4 ленты, `PROTO_VERSION 4`, не релиз). Роли на стенде менялись
  (gateway/узел 1 — на разных COM-портах, см. диспетчер устройств Windows);
  второй узел может отсутствовать.
  Платы прошиты 2.3.0-dev.
- **v2.2.0** — тег на `main`, GitHub Release с ассетами
  `ledhub-2.2.0-{gateway,node}.zip` (SHA-256 в релиз-нотах):
  https://github.com/Immorphix/esp32-led-hub/releases/tag/v2.2.0
- **v2.1.0** — тег `v2.1.0` (коммит `cbb008f`), GitHub Release опубликован
  2026-12-08 с ассетами `ledhub-2.1.0-{gateway,node}.zip` (SHA-256 в
  релиз-нотах). Архивы есть только в GitHub Releases, локальных копий нет.
- v2.0.0 — тег `eca49f7`, GitHub Release с gateway/node zip.
- `README.md` — под 2.3 (dev): прошивка, provision, set_wifi, поиск IP,
  веб-мастер, дубли/BLE-арбитраж, NVS-пароль, Qt-голос/анимации/устройства
  и сборка `.exe`.

## Следующие шаги (порядок)

1. P3: пробелы в SSID/пароле.
2. (Опционально) проверить смену канала роутера: 11 → 6 → узлы должны
   пересканировать и вернуться; вернуть Auto. Живой `wifi off` — только
   когда пароль Wi-Fi под рукой (команда стирает сохранённую сеть).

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
