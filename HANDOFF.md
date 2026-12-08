# LED Hub — handoff (2026-12-08, после STA/APSTA и BLE-статуса)

Этот файл — точка входа для нового чата. Сначала прочитать его и `TODO.md`,
затем `git log --oneline -8 && git status --short`.

## Важно перед любыми действиями

- **Не открывать COM7 без необходимости.** pyserial при открытии дёргает
  DTR→GPIO0 и может оставить ESP в DOWNLOAD. Рабочая последовательность:
  `dtr=False`, импульс `rts=True/False`, при закрытии оставить
  `dtr=False, rts=False`.
- Шлюз сейчас в домашней сети: **192.168.0.136** (DHCP, адрес может смениться).
- После прошивки/сброса узлы возвращаются ~4–11 с: теряют HELLO, сканируют каналы.

## Железо и сеть

- 3× ESP32-S3 (QFN56 v0.2), 16 МБ flash, 8 МБ PSRAM, CH343 (VID 1A86 / PID 55D3).
- **COM7 — gateway**, MAC `1C:DB:D4:78:F3:64`.
- **COM5 — node 1**, MAC `3C:0F:02:D6:6E:24`.
- **COM6 — node 2**, MAC `3C:0F:02:D8:79:88`.
- Две физические BLE-ленты LEDnetWF. **Оба узла знают одни и те же MAC лент.**
  Каждая лента держит одно BLE-подключение, поэтому её обслуживает ровно один
  узел; узлы делят ленты (`2/0`, `1/1`, `0/2`). После прошивки 2.1.0:
  **node 1 — `BLE 1/2`, node 2 — `BLE 1/2`**, оба ESP-NOW ONLINE.
  При выключении узла его ленты подхватывает второй за ~11 с; при возврате
  BLE не отбирается. Команда конкретному узлу действует только на его ленты,
  `on`/`rgb`/`bri` без номера — на все. На странице бейджи `BLE`/`нет BLE`
  и строка `BLE: N/2`.
- Роутер Tenda `192.168.0.1`. 2,4 ГГц — SSID **`hata`**, WPA2-PSK; 5 ГГц —
  `hata_5G`; сети раздельные, band steering выключен. 2,4 ГГц: Auto, текущий
  канал 11, 20/40 (фактически 40). Настройки роутера **не меняли**.
- Шлюз STA: `hata`, `192.168.0.136`, канал 11, RSSI ≈ −21.
- SoftAP: `LED-Hub` / `ledhub12345` / `192.168.4.1`.

## Как открыть веб-мастер

- Из домашней сети: `http://192.168.0.136/`.
- Через AP: подключиться к `LED-Hub`, открыть `http://192.168.4.1/`.
  В шапке страницы печатается `LAN <ip>` — адрес в домашней сети.
- Найти IP: `info` по serial (`sta_ip=...`), `python tools/set_wifi.py --port COM7 --status`,
  либо DHCP client list роутера.
- API: `GET /api/state` (JSON, `sta_ip`, `nodes[].strips[].ble`),
  `GET /api/cmd?token=...` (токен уже в странице), обновление раз в секунду.

## Прошивка (`firmware/src`)

- PlatformIO pioarduino `61.04.00` (Arduino core 4.0.0 / IDF 6.1), NimBLE 2.6,
  `partitions_16mb.csv`; env `gateway` (USB+SoftAP+ESP-NOW+HTTP, без BLE) и
  `node` (BLE-ленты+ESP-NOW, без web).
- Сборка 2.2.0: gateway RAM 22.3% / Flash 16.8%, node 17.2% / 19.3%.
- STA: `WiFi.mode(WIFI_AP_STA)`, `WiFi.begin` из NVS; узлы при потере мастера
  >6 с сканируют каналы 1..11 по 500 мс (world-safe country `"01"`) и находят
  шлюз.
- Команды: `wifi ssid <ssid>`, `wifi pass <pass>`, `wifi off`, `wifi` (статус);
  только на gateway. `sta_ip` в `/api/state` и на странице.
- `PROTO_VERSION 3`; `WireStrip` = 12 байт (power/bri/rgb/`ble`/MAC ленты),
  `StatusPayload` = 28 байт. JSON отдаёт `ble` и `bleMac` на ленту;
  страница показывает `BLE 2/2` и бейджи.
- BLE-скан: gateway `scan` → команда `CmdKind::Scan` всем online-узлам;
  узел отдаёт найденные LEDnetWF кадрами `MsgType::BleDevice`
  (`[FOUND] device <mac> <rssi> <name>`); MAC для UI разворачивается из LE.
- MAC ленты: `node <id> mac <1|2> <mac>` → `MsgType::SetStripMac`;
  `node <id> mac clear <1|2>` пишет `00:00:...`; `mac show` печатает кэш.
- ESP-NOW: кадры из callback складываются в очередь и разбираются в `loop()`;
  ACK + 3 ретрая по 80 мс; дедуп seq; `fw` санитизируется; JSON 6 КБ.
- Веб-мастер: `esp_http_server`, `/`, `/api/state`, `/api/cmd` с токеном,
  polling 1 Гц. WebSocket пока нет.
- **Провижининг:** `python tools/provision.py --node COM5=1 --node COM6=2 --gateway COM7`.
- **Wi-Fi:** `python tools/set_wifi.py --port COM7 --ssid hata` (пароль вводится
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
- **P3:** поднять `PROTO_VERSION` до 2 (layout статуса изменился); NVS-пароль
  plaintext; `/2` на странице жёстко; при дублях команды на узел без BLE
  меняют только его логическое состояние.
- Не сделано: WebSocket `/ws`, OTA, шифрование ESP-NOW, статический MAC fallback,
  `mac clear N`/per-node MAC в UI, режим «один узел»/скрытие standby.

## Python и Qt

- `ledhub/` — config, voice/nlu, voice/recognition, hardware/protocol, ports,
  link, domain/strips, domain/scenes, domain/animations, ui/theme, app.
- `SerialLink`: probe, baud 921600, DTR/RTS reset при открытии и отпускание
  при закрытии; проверено на COM7. Проба ждёт `[STATUS]`/`[READY]` до 2 с
  (шлюз с Wi-Fi грузится дольше), статусы различают «занят другим
  приложением», «плата не ответила» и «недоступен».
- `ledhub/__main__.py` держит `QLockFile`: второй экземпляр показывает
  предупреждение и выходит, чтобы два процесса не сбрасывали плату на COM7.
- **Настольное приложение:** `cd D:\RGB && python -m ledhub`. PySide6:
  3 вкладки, serial-мост, порт/baud, названия лент, ночной сценарий.
  Offscreen-smoke и реальный COM7 проходят.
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
- **PyInstaller:** `run_ledhub.py` + `LED_Hub.spec` (onedir, PySide6, Vosk
  DLL), `build_exe.bat`; модель внешняя. Тесты — **167 зелёных**, включая
  offscreen Qt, вкладку устройств и блокировку второго экземпляра.
- **Не перенесено:** индикатор трея; живой тест микрофона с реальной речью
  ещё не проводился (fake backend + offscreen покрыты). Старый Tk
  `led_hub.py` — legacy.

## Git / релиз

- Ветка `feat/qt-voice-animations` — Qt-голос, анимации, PyInstaller,
  вкладка устройств, прошивка 2.2.0/`PROTO_VERSION 3`; база — `main` после
  v2.1.0. Ветка прошивки `fix/p2-proto` уже влита; `main`/`origin/main` —
  на `122dd31`. Все три платы прошиты 2.2.0 (gateway + оба узла).
- **v2.1.0** — тег `v2.1.0` (коммит `cbb008f`), GitHub Release опубликован
  2026-12-08 с ассетами `ledhub-2.1.0-{gateway,node}.zip` (SHA-256 в
  релиз-нотах). Те же архивы — в `dist/release`.
- v2.0.0 — тег `eca49f7`, GitHub Release с gateway/node zip.
- `README.md` — под 2.2 (dev): прошивка, provision, set_wifi, поиск IP,
  веб-мастер, дубли/BLE-арбитраж, NVS-пароль, Qt-голос/анимации/устройства
  и сборка `.exe`. Релиз 2.2.0 ещё не выпущен.

## Следующие шаги (порядок)

1. Живой тест микрофона: `python -m ledhub`, кнопка «Включить микрофон»,
   фразы «включи свет», «затухни через 5 секунд», «перелив». Проверить
   модель/микрофон и отсутствие ложных срабатываний. Затем влить
   `feat/qt-voice-animations` в `main` и выпустить **2.2.0**
   (прошивка 2.2.0/PROTO 3 + Qt-голос/анимации/устройства).
2. P3: результат `disconnect` в `stopSta`; пробелы в SSID/пароле;
   остальные статусы `begin`. WebSocket, OTA, шифрование, статический
   fallback, per-node MAC/`mac clear`, UI для одного узла/standby,
   индикатор трея, удаление legacy Tk.
3. (Опционально) проверить смену канала роутера: 11 → 6 → узлы должны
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
