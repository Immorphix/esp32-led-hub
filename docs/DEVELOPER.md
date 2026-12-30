# LED Hub — руководство разработчика

> Пользовательская инструкция «скачал → запустил» — в [README.md](../README.md).
> Голосовые модели, ссылки на Vosk и альтернативы — в [docs/SPEECH_MODELS.md](SPEECH_MODELS.md).
> Версия main: 2.8.0.

Управление BLE-лентами LEDnetWF через ESP32-S3: шлюз + узлы по ESP-NOW,
веб-мастер на шлюзе и настольное приложение на PySide6.

- **Шлюз** (`gateway`, COM(N)) — USB-протокол, SoftAP, ESP-NOW и веб-сервер. (пример, у вас может быть другой порт)
- **Узлы** (`node`, COM(N)/COM(N)) — BLE-ленты и ESP-NOW: до **четырёх** лент на узел. (пример, у вас могут быть другие порты)
  Прошивка у всех узлов одинаковая, различается только `node_id` в NVS.
- **Веб-мастер** — тёмная страница на `esp_http_server`, доступна по SoftAP
  `LED-Hub` и, если настроен Wi-Fi, по домашней сети.
- **Приложение** — `python -m ledhub` (PySide6) или готовый
  `dist\LED_Hub\LED_Hub.exe`; работает по USB без сети.

Последний релиз — **2.8.0** (PROTO 4: рефакторинг прошивки + host-тесты, режим all-in-one экспериментально, авто-добавление BLE-устройств, P3 пробелы в SSID/пароле, broadcast-команды, CI прошивок).
В `main` сейчас **2.8.0**.

Что нового — в
[GitHub Releases](https://github.com/Immorphix/esp32-led-hub/releases/tag/v2.8.0).

## Что умеет

- Несколько узлов, на каждом до **четырёх** BLE-лент LEDnetWF; в приложении —
  список реальных лент (узел, слот, MAC, имя, `ONLINE`).
- Автопоиск узлов: шлюз рассылает `HELLO`, узел отвечает `HELLO_ACK`
  (MAC, прошивка, число лент); offline через 6 с.
- Шлюз запоминает MAC найденных узлов в NVS (`node_mac_1`…`node_mac_8`) и после перезагрузки показывает их offline до первого `HELLO_ACK`/`STATUS` (статический MAC fallback).
- Опциональное шифрование ESP-NOW (PMK+LMK) общим ключом в NVS (`espnow_key`, команды `espnow key ...`).
- Веб-статус по WebSocket `/ws` (при обрыве — опрос `/api/state` раз в 2 с) и OTA узлов через Wi-Fi шлюза (`/api/ota`, `/api/ota/start`, до 3.5 МБ).
- Прикладной ACK и 3 ретрая команд; дедуп статусов.
- Узлы сами находят канал шлюза: если роутер сменил канал, узел пересканирует
  эфир и вернётся к мастеру.
- BLE-скан с узлов (`scan` → `[FOUND] device <mac> <rssi> <name>`) и привязка
  MAC к конкретной ленте узла (`node N mac S <mac>` / `mac clear`).
- Веб-управление: питание, цвет, яркость по каждому узлу и ленте.
- Настольное приложение (Qt): реальные ленты и команды конкретной ленте,
  голос (Vosk), анимации, сценарии, порт/baud, имена лент, BLE-скан.
- Вкладка «Сценарии» (Qt): встроенные ночной режим и PIR + кастомные сценарии —
  мастер (название, реальные ленты, общая длительность, 1..32 шагов, повтор),
  шаги «Цвет/Яркость/Питание/Пауза/Мигание» с длительностью и плавным переходом,
  таймлайн и прогресс, предпросмотр без отправки на ленты и запуск/стоп на
  выбранных лентах, копирование/удаление, сохранение в `custom_scenarios`. Для встроенных «Ночного режима» и PIR в UI тоже выбираются реальные ленты; пустое поле targets — легаси-режим старого target для совместимости.

## Архитектура

```text
                 USB (COM(N))             ESP-NOW (2.4 ГГц)
  ПК ──────────────────────────── gateway ──────────────────── node 1 ── BLE ── лента 1..4
   │                               │  SoftAP LED-Hub                node 2 ── BLE ── лента 1..4
   │                               └─ HTTP /  (веб-мастер)
   └─ python -m ledhub (COM(N))
```

- Шлюз и узлы общаются кадрами `version, type, node, seq, len, payload, CRC16`.
- Команда `1 on`/`2 rgb …` адресует узел и применяется к обеим его лентам;
  конкретная лента — `node <id> <strip> …`.
- `rgb` — базовый цвет, `bri` — яркость; масштабирование делает прошивка
  (один раз).

## Запуск из исходников (Python/USB)

1. Python 3.12 и dev-зависимости (pytest, pyinstaller; runtime-пакет можно поставить через `requirements.txt`):

   ```powershell
   python -m pip install -r requirements-dev.txt
   ```

2. Подключить шлюз по USB (COM(N), CH343) и запустить (пример, у вас может быть другой порт):

   ```powershell
   cd <путь-к-репозиторию>
   python -m ledhub
   ```

3. Приложение само найдёт порт и скорость (921600). Порт/baud можно задать
   во вкладке «Устройства»; они сохраняются в `led_hub_config.json`.

Вкладки: **Управление**, **Сценарии**, **Устройства**. В «Управлении» —
список реальных лент из `status json` (узел, слот, имя, BLE-статус), выбор
цели (все ленты или конкретная), кнопка микрофона и анимации
«Затухание»/«Перелив»/«Стоп»; во «Сценариях» — «Тест движения». Голос
работает непрерывно: команда срабатывает по финальной фразе или по
стабильному частичному результату (≥1 с). Модель Vosk не хранится в репозитории: приложение качает её в `%LOCALAPPDATA%\LEDHub\models\` (или берёт `LEDHUB_VOSK_MODEL`/`LEDHUB_MODELS_DIR`). Подробности, ссылки на официальные модели и альтернативные движки — в [docs/SPEECH_MODELS.md](SPEECH_MODELS.md).

В «Устройствах» — COM-порт и скорость, список лент (`ONLINE`, MAC ленты,
узел, слот), BLE-скан (`scan`), привязка найденного MAC к выбранной ленте
(`node N mac S <mac>`), очистка (`node N mac clear S`), имена по MAC и
кнопка «Управлять» — она делает ленту целью в «Управлении». Команды идут на
конкретную ленту: `node N S <команда>`. Уже подключённые ленты не
рекламируются, поэтому BLE-скан может их не показать — это нормально.
По умолчанию MAC лент не заданы (`00:00:…`): назначьте их во вкладке
«Устройства» или командой `node N mac S <mac>`.

Окно сворачивается в системный трей: двойной клик по иконке возвращает окно,
в меню — «Открыть»/«Выход».

## Сборка .exe из исходников (PyInstaller)

```powershell
.\build_exe.bat
```

Скрипт ставит `requirements-dev.txt`, собирает `dist\LED_Hub\LED_Hub.exe` (onedir, PySide6 + Vosk runtime) по `LED_Hub.spec`. Модель Vosk в `dist` не копируется — приложение скачивает её в `%LOCALAPPDATA%\LEDHub\models` по кнопке микрофона (или берите `LEDHUB_VOSK_MODEL`). Готовый архив для пользователя без модели собирается `python tools\make_release.py --version 2.7.2`, проверяется `python tools\verify_release.py --manifest ...`; модель выкладывается отдельным ассетом `vosk-model-small-ru-0.22.zip`.

## Быстрый старт: прошивка

Требуется PlatformIO (pioarduino `61.04.00`, Arduino core 4.0.0 / ESP-IDF 6.1).

Если PlatformIO ещё не установлен:

```powershell
python -m pip install platformio
```

```powershell
cd firmware
pio run -e gateway
pio run -e node
pio run -e allinone   # всё-в-одном: шлюз + локальный узел с BLE-лентами
```

Host-тесты чистой логики прошивки (без железа, нужен системный g++ — WSL/Ubuntu/CI или MSYS2 на Windows):

```powershell
cd firmware
pio test -e native
```

В CI (`.github/workflows/ci.yml`) job `firmware` на `ubuntu-latest` запускает `pio test -e native`, `pio run -e gateway` и `pio run -e node`.

Прошивка через esptool (надёжнее, чем `pio upload` на 460800 — он может зависнуть):

```powershell
$env:PYTHONIOENCODING='utf-8'
python -m esptool --chip esp32s3 --port COM(N) --baud 115200 `
  --before default-reset --after hard-reset write-flash -z `
  --flash-mode dio --flash-freq 80m --flash-size detect `
  0x0  .pio\build\gateway\bootloader.bin `
  0x8000 .pio\build\gateway\partitions.bin `
  0xF000 $env:USERPROFILE\.platformio\packages\framework-arduinoespressif32\tools\partitions\boot_app0.bin `
  0x20000 .pio\build\gateway\firmware.bin
```

Важно: в `partitions_16mb.csv` раздел `otadata` находится по адресу `0xF000`, поэтому `boot_app0.bin` пишется по `0xF000`, а не по `0xe000`.

Для узлов те же адреса, но путь `.pio\build\node` и порт `COM(N)` или `COM(N)`:
`--port COM(N)` вместо `--port COM(N)`, а в путях `.pio\build\gateway` → `.pio\build\node`.
Готовые архивы `ledhub-2.6.0-gateway.zip` и `ledhub-2.6.0-node.zip` лежат
в GitHub Releases (2.6.0) — внутри те же четыре `.bin` и адреса выше.

После прошивки раздайте узлам номера (шлюз должен быть запущен):

Шлюз должен быть запитан, узлы — подключены по USB; `nodeid` — от 1 до 8.

```powershell
python tools\provision.py --node COM(N)=1 --node COM(N)=2 --gateway COM(N)
```

Проверка: на шлюзе `nodes` — оба узла должны быть `ONLINE`.

Если Wi-Fi ещё не настроен, веб-мастер уже работает через SoftAP: подключитесь к `LED-Hub` (пароль генерируется при первом старте шлюза и печатается в serial как `[AP] password=...`; показать текущие пароль и токен — команда `web`) и откройте `http://192.168.4.1/`. STA нужен только для доступа из домашней сети.

### Wi-Fi для веб-мастера (необязательно)

Нужна сеть **2,4 ГГц** (ESP32 не умеет 5 ГГц), WPA2/WPA2-WPA3.
SSID и пароль вводятся локально; пароль не пишется в чат/логи. Пробелы в
SSID и пароле значимы (в том числе ведущие и хвостовые): в командах
`wifi ssid <значение>` / `wifi pass <значение>` ровно один пробел после
ключевого слова — разделитель, остальное считается значением.

```powershell
python tools\set_wifi.py --port COM(N) --ssid <SSID>
```

Скрипт попросит пароль, отправит его в шлюз и покажет строку:

```text
[WIFI] connected ssid=<SSID> ip=<IP> ch=11
```

Отключить Wi-Fi: `python tools\set_wifi.py --port COM(N) --off` — шлюз
отключается от роутера и остаётся в режиме SoftAP (`192.168.4.1`).
Статус: `python tools\set_wifi.py --port COM(N) --status`.
Пароль Wi-Fi хранится в NVS зашифрованным (`wifi_pass_enc`: SHA-256-CTR + тег, ключ из MAC платы); старый открытый `wifi_pass` мигрирует при первом старте. Это защита от простого дампа NVS, но не полноценное flash/NVS-шифрование.

### Как найти адрес шлюза

IP выдаёт роутер по DHCP и он может измениться после перезагрузки — это нормально.
Способы узнать текущий адрес:

1. **Со страницы по SoftAP:** подключитесь к Wi-Fi `LED-Hub` (пароль — см. `[AP] password=...` в serial или команду `web`), откройте `http://192.168.4.1/` — в шапке будет `LAN <ip>`
   (адрес в домашней сети).
2. **По serial:** команда `info` печатает `sta_ip=...`, команда `wifi` —
   `[WIFI] status=... ip=...`.
3. **В роутере:** список клиентов DHCP/DHCP Client List; ищите шлюз по MAC
   или имени.
4. **В логе при настройке:** `set_wifi.py` печатает `[WIFI] connected ... ip=...`.

Открывайте `http://<ip>/` с любого устройства домашней сети. Если шлюз не
подключён к Wi-Fi, веб-мастер доступен только через `http://192.168.4.1/`.

## Веб-мастер

- SoftAP: `LED-Hub`, адрес `192.168.4.1`; пароль генерируется при первом старте и хранится в NVS (`ap_pass`), меняется командой `web pass <8..63>` + `reboot`.
- Страница: статус, RSSI, прошивка, uptime, управление каждой лентой.
- API: `GET /api/state` — JSON, `GET /api/cmd` — команды; оба требуют токен в заголовке `X-LEDHub-Token` (constant-time сравнение; в URL query токен не принимается). Токен генерируется при первом старте в NVS `web_token`, печатается в serial `[WEB] token=...` и подставляется в страницу. Сменить: `web token <8..32, A-Za-z0-9_->` + `reboot`. Статус приходит по WebSocket `/ws` (раз в ~1 с); при обрыве страница сама переходит на опрос `/api/state` (раз в 2 с).
- Канал SoftAP следует за STA: если шлюз подключён к роутеру, AP и ESP-NOW
  живут на канале роутера.
- Веб-секреты по serial: `web` или `web status` — показать текущие токен и пароль AP; `web pass <пароль>` (8..63 printable ASCII) и `web token <токен>` (8..32 символа `A-Za-z0-9_-`) сохраняют значения в NVS и применяются после `reboot`.

## Сценарии (Qt)

- **Встроенные:** «Ночной режим» и «Датчик движения (PIR)» — в общем списке. В формах используется `TargetPicker` с реальными лентами; `NightScene.targets`/`MotionScene.targets` — `all`/`mac:<mac>`/`node:<N>:<S>`, пустое значение `targets=()` оставлено легаси-режимом по старому `target` для совместимости. PIR в явном режиме применяет общий профиль `s1_fade`/`s1_color` ко всем выбранным лентам; `s2_*` сохраняются в конфиге для старых настроек. Ночной режим шлёт `node N S on/bri/rgb` через `set_*` и обновляет состояние слотов.
- **Мои сценарии:** кнопка «＋ Создать» открывает мастер: название, выбор реальных лент (или «Все ленты»), общая длительность, количество шагов 1..32, повтор «Один раз / N раз / Бесконечно». Мастер создаёт N шагов с равной длительностью.
- **Редактор шагов:** карточки с действием, параметрами, «Длительностью, с» и «Переходом, с»; кнопки ↑/↓, дублировать, удалить и быстрые «+ Цвет/+ Яркость/+ Мигание/+ Пауза/+ Питание». Переход — часть времени шага в начале (2 с плавно + 3 с держать внутри шага 5 с). Действия: цвет, яркость, вкл/выкл, пауза, мигание (количество × период); цвет/яркость/мигание автоматически включают ленту, у выключения переход работает как затухание.
- **Цели** хранятся стабильно: `all`, `mac:<mac>`, `node:<N>:<S>`; недоступные/offline ленты пропускаются с сообщением. Запуск не меняет выбранную цель в «Управлении».
- **Запуск:** «▶ Предпросмотр» проигрывает таймлайн/прогресс без команд на ленты (`dry_run`), «▶ Запустить» шлёт команды `node N S …`, «■ Стоп» отменяет; ручная команда/голос тоже отменяют сценарий. После завершения ленты остаются в конечном состоянии (автовозврата нет).
- Сценарии сохраняются в `led_hub_config.json` в ключе `custom_scenarios` (после `scenarios`); старые конфиги читаются без изменений. Копия/удаление сохраняются сразу, правки шагов — по «Сохранить настройки»; при переключении/закрытии с несохранёнными правками приложение спрашивает подтверждение.
- Выбор лент встроенных сценариев: `domain/targets.py` (`resolve_targets` для `all`/`mac:`/`node:N:S`, только `node_online`); `NightAction.slots` + `plan_night_slots`, `app.night_action`/`apply_night`; `MotionFrame.frames` + `motion_frames_for`, `AnimationController._motion_targets`; `TargetPicker.clear_selection()` для легаси-режима; `scenarios_tab.py` хранит `_night_legacy`/`_motion_legacy`, общий профиль PIR и обновляет все три пикера в `refresh_slots`.

## Несколько узлов, дубли и BLE-арбитраж

По умолчанию оба узла знают **одни и те же MAC двух лент**. Каждая BLE-лента
LEDnetWF держит только одно центральное подключение, поэтому каждую ленту
физически обслуживает ровно один узел. Кто именно — решает гонка подключений:
узлы могут поделить ленты как `2/0`, `1/1` или `0/2`.

- `BLE: N/4` на странице — сколько лент держит этот узел; на каждой ленте
  бейдж `BLE` или `нет BLE`.
- Если выключить узел, его ленты подхватывает второй примерно за 11 секунд.
  Когда узел возвращается, BLE он уже не отбирает — ленты остаются у того,
  кто подключился первым.
- Команда конкретному узлу (`1 on`, `node 1 …`) физически действует только
  на те ленты, которые он сейчас держит; логическое состояние остальных лент
  всё равно обновится на обоих узлах. Для гарантированного управления всеми
  лентами используйте команды без номера узла: `on`, `rgb`, `bri` — шлюз
  рассылает их всем узлам.
- Чтобы закрепить ленты за узлами, задайте каждому узлу свои MAC:
  `mac 1 <mac>` / `mac 2 <mac>` на соответствующем узле. В Qt это можно
  сделать во вкладке «Устройства»: выбрать ленту/слот, привязать MAC (`node N
  mac S <mac>`) или очистить (`node N mac clear S`).
- `PROTO_VERSION` должен совпадать у шлюза и всех узлов (в 2.3 — версия 4).
  Кадры другой версии отбрасываются, поэтому все платы прошиваются одной
  сборкой.

## Протокол шлюза (USB)

```text
on / off / rgb R G B / bri 0..100   все ленты всех узлов
1 on, 2 rgb R G B                   узел 1/2 (обе его ленты)
node 1 2 rgb R G B                  узел 1, лента 2
node 1 4 rgb R G B                  узел 1, лента 4 (1..4)
bri 50                              яркость всех лент
status / status json                состояние и JSON
nodes                               таблица узлов (MAC, RSSI, fw, ONLINE)
nodeid N                            записать id узла в NVS (1..8)
wifi ssid <ssid> / wifi pass <pw>   настройки STA (только шлюз)
wifi / wifi off                     статус / отключить и стереть сеть
espnow / espnow key                 статус шифрования и ключ ESP-NOW
espnow key gen / espnow key clear   сгенерировать / удалить ключ (NVS, reboot)
espnow key <32 hex>                 задать ключ ESP-NOW (одинаковый на шлюзе и узлах)
scan                                BLE-скан на узлах, результаты [FOUND]
node 1 mac 2 aa:bb:cc:dd:ee:ff           привязать MAC ленты 2 узла 1
node 1 mac clear 2                  забыть MAC ленты (узел отключит её)
mac / mac 1 <mac>                   MAC локальных лент (на узле)
info                                FW, чип, AP, STA IP, канал, heap
baud 921600                          скорость UART (NVS)
ping / ver / reboot / help
```

Ответы: `[STATUS]`, `[READY]`, `[NODES]`, `[WIFI]`, `[OK]`, `[ERR]`.

## Шифрование ESP-NOW

По умолчанию ESP-NOW работает без шифрования. Шифрование (PMK+LMK) включается общим ключом на всех платах:

1. На шлюзе выполни `espnow key gen` — ключ (32 hex-символа) сгенерируется и сохранится в NVS (`espnow_key`).
2. На каждом узле задай тот же ключ: `espnow key <32 hex>` (можно скопировать выведенный шлюзом ключ).
3. Перезагрузи шлюз и все узлы командой `reboot` — после старта в serial будет `[ESPNOW] encrypt=on`.

Broadcast `HELLO` остаётся без шифрования (по нему узлы находят шлюз), а unicast-кадры (`Command`, `Status`, `Ack`, `HelloAck`) шифруются. `espnow` или `espnow key` показывают `encrypt=on/off` и ключ; `espnow key clear` снимает ключ (после `reboot`). Если ключ не совпадает, узел не сможет обменяться с шлюзом. Изменения ключа применяются только после перезагрузки. При отсутствии или ошибке PMK в boot-логе выводится `[ESPNOW] WARNING: encryption disabled (no valid key)`. Узел принимает кадры только от известного MAC мастера (до знакомства — только `Hello`), шлюз игнорирует `Status`/`BleDevice` от неизвестных MAC; broadcast `Hello` остаётся открытым (ограничение ESP-NOW).

## OTA узлов через Wi-Fi шлюза

Шлюз принимает бинарник узла по Wi-Fi (HTTP API) и передаёт его узлу по ESP-NOW порциями (`OtaBegin` → `OtaData` 64 Б → `OtaEnd`, с ACK и ретраями). Файл временно хранится в SPIFFS шлюза (`/node.ota`). Лимит — 3.5 МБ.

`OtaBeginPayload` (36 байт) содержит размер и SHA-256 образа; шлюз печатает `[OTA] sha256=...` при старте. Узел обновляет SHA-256 только для принятых (не дублирующих) `OtaData`, на `OtaEnd` сверяет размер и хеш (при ошибке — `OtaAck` статус 6 и `esp_ota_abort`), затем вызывает `esp_ota_end`. Старый узел игнорирует хвост `OtaBegin`, но новый узел требует новый шлюз — обновляйте шлюз первым.

Условия: узел online (есть в таблице шлюза), токен — `web_token` (serial `[WEB] token=...` или команда `web`).

```powershell
curl.exe -X POST --data-binary "@firmware\.pio\build\node\firmware.bin" `
  -H "X-LEDHub-Token: <WEB_TOKEN>" `
  "http://<IP-шлюза>/api/ota"

curl.exe -X POST -H "X-LEDHub-Token: <WEB_TOKEN>" `
  "http://<IP-шлюза>/api/ota/start?node=1"
```
Вместо `curl.exe` можно использовать `Invoke-WebRequest -Method Post -InFile ... -ContentType application/octet-stream`.

Ответы JSON: `{"ok":true,"size":...}` на загрузку, `{"ok":true}` на старт; ошибки — `{"ok":false,"error":"..."}` с кодом 400/403/409/413. Прогресс и итог печатаются в serial шлюза: `[OTA] start node ...`, `[OTA] 131072/1232532`, `[OTA] complete node ...`, при ошибке `[OTA] abort: ...`. После `OtaEnd` узел проверяет образ (`esp_ota_end`), переключает загрузочный раздел и перезагружается. Во время OTA не выключайте питание узла и шлюза. Повтор кадра при потере ACK идемпотентен: узел повторно подтверждает уже записанный блок и повторный `OtaEnd`.

## Голос и модель Vosk (разработка)

- `ledhub/voice/model_manager.py`: `models_root()` (`LEDHUB_MODELS_DIR` → `%LOCALAPPDATA%\LEDHub\models` → `~/.local/share/LEDHub/models`), `download_model()` (GitHub-зеркало `releases/latest/download/vosk-model-small-ru-0.22.zip`, fallback на alphacephei.com; staging, проверка путей zip, прогресс, `ModelDownloadError`), `ensure_model()`, CLI `python -m ledhub.voice.model_manager`.
- `ledhub/voice/recognition.py`: поиск модели в explicit → env → рядом с exe → `models_root()/default` → другие установленные модели в `models_root()` → `_MEIPASS` → репозиторий → cwd.
- `tools/download_vosk_model.py` — CLI-загрузчик (`--model`, `--dir`, `--print-urls`).
- UI: `ledhub/ui/qt/model_download_dialog.py` (диалог с прогрессом/отменой, `ask_model_action`, `download_model_interactive`), `main_window._toggle_mic` предлагает скачать модель/открыть страницу моделей.
- Модель в git/архив приложения не входит; в релизе — отдельный ассет `vosk-model-small-ru-0.22.zip`.

## Настройки (led_hub_config.json)

- В исходниках путь по умолчанию — `Path("led_hub_config.json")` (cwd), как раньше.
- В frozen-exe `config.default_config_path()`: существующий `led_hub_config.json` рядом с exe → он; иначе каталог exe, если в него можно писать (проверка probe-файлом); иначе `%LOCALAPPDATA%\LEDHub\led_hub_config.json` (каталог создаётся).
- В Windows-архив релиза `led_hub_config.json` не кладётся (личные данные); при первом запуске создаётся рядом с exe/в LocalAppData.
- Ключ `custom_scenarios` (после `scenarios`) хранит пользовательские сценарии: `ScenarioStep`, `UserScenario`; старые конфиги совместимы.

## Автопоиск порта и роль платы

- `ledhub/hardware/ports.py`: скоринг CH343/Espressif и порядок кандидатов.
- `link.py`: `probe_board` (status/[STATUS]/[READY]), `detect_gateway` (команда `nodes` → `[NODES]`: шлюз), `_detect` сначала ищет шлюз; ответивший узел держится fallback’ом и используется, только если шлюз не найден; `Auto` в «Устройствах» сбрасывает forced_port/baud.
- `devices_tab.py`: «Авто (рекомендуется)» первым, baud скрыт (подбирается автоматически), легаси-блок имён на 2 ленты убран из UI.
- Текст ошибки при отсутствии платы подсказывает USB-кабель/драйвер CH343/занятый COM-порт.

## Сборка релиза и проверка

После значительных изменений Qwen4 оценивает, нужен ли новый GitHub Release: смотрит, есть ли пользовательские изменения или важные исправления, прошли ли тесты и сборки, и предлагает «выпускать / не выпускать». Релиз — это оформленная версия для пользователей, а не каждый коммит; если версия в main выше последнего релиза, причина должна быть понятна. При выпуске готовятся тег, ассеты через `make_release.py`, проверка `verify_release.py` и GitHub Release с описанием.

- `tools/make_release.py --version 2.8.0 [--out-dir ...]`: собирает 5 ассетов — `ledhub-<ver>-windows-x64.zip` (LED_Hub.exe + `_internal` + README_START/THIRD_PARTY_NOTICES, БЕЗ `led_hub_config.json` и без Vosk-модели), `vosk-model-small-ru-0.22.zip` (из `%LOCALAPPDATA%\LEDHub\models`), `ledhub-<ver>-gateway.zip`, `-node.zip` и `-allinone.zip` (плоско: bootloader/boot_app0/partitions/firmware/firmware.factory.bin/README_FLASH), плюс `release_manifest.json`.
- `tools/verify_release.py --manifest <...> [--no-smoke]`: проверяет размеры/SHA-256/zip-структуру/отсутствие конфига/модели в app-zip и запускает `LED_Hub.exe --smoke` из распакованного архива.
- Подпись Windows exe: `docs/SIGNING.md`, `.github/workflows/sign-windows.yml` (SignPath Foundation), `packaging/signpath-artifact-config.xml`; PE-метаданные `ProductName=LED Hub`/`ProductVersion=FW_VERSION` задаются в `LED_Hub.spec`.
- `packaging/README_START.txt`, `README_FLASH.txt`, `THIRD_PARTY_NOTICES.txt` — тексты внутри архивов.
- Прошивка: `firmware.factory.bin` одним файлом по 0x0; `boot_app0.bin` по 0xF000 (не 0xe000).

## Структура репозитория

```text
ledhub/                 Python-ядро и Qt-оболочка
  app.py                команды, слоты реальных лент, голос, события
  config.py             AppConfig, сцены, target_mac, конфиг
  hardware/             protocol, ports, SerialLink
  domain/               StripState, сцены, кадры анимаций
  voice/                NLU (nlu.py), Vosk-worker (recognition.py), model_manager.py
  ui/qt/                PySide6-окно, вкладки, голос и QTimer-анимации, model_download_dialog.py
firmware/src/           прошивка gateway/node/allinone (PlatformIO)
  main.cpp              общий рантайм setup/loop, очередь кадров, UART, кнопка, LED
  app/                  общие объекты и помощники (common.h/cpp)
  gateway/              роль шлюза: Wi-Fi AP/STA, веб-мастер, маршрутизация, OTA узлов (и self-OTA в allinone)
  node/                 роль узла: BLE-ленты, applyLocal, node-OTA, скан каналов; локальный API для allinone
  security/             шифрование Wi-Fi пароля в NVS (wifi_pass + чистый wifi_pass_core)
  ota/                  чистые OTA state machine (gateway_ota, node_ota)
  proto/                frame (ESP-NOW кадры/CRC), serial_proto (парсер UART), status_json
  net/                  espnow_link, registry (таблица узлов, seq/таймауты)
  led/                  lednetwf + lednetwf_proto (BLE-ленты/пакеты, только узел)
  web/                  web_server, web_query, web_page (только шлюз)
firmware/test/test_*/   host-тесты прошивки (Unity, env:native; 5 сьютов, 91 тест)
docs/                   PROTOCOL.md, ARCHITECTURE.md, DEVELOPER.md, HISTORY.md, SPEECH_MODELS.md, SIGNING.md
packaging/              тексты архивов (README_START, README_FLASH, THIRD_PARTY_NOTICES)
tools/                  provision.py, set_wifi.py, download_vosk_model.py, make_release.py, verify_release.py, gen_protocol_manifest.py
tests/                  709 тестов (pytest), включая offscreen Qt, устройства, сценарии, загрузку модели, роль портов, упаковку релиза, встроенные Night/PIR targets, синхронность protocol_manifest.json и авто-добавление устройства из списка активных
run_ledhub.py           точка входа для PyInstaller
LED_Hub.spec            onedir-сборка Qt + Vosk
```

## Ограничения 2.7

- `PROTO_VERSION 4`: шлюз и все узлы прошиваются одной сборкой 2.7.
- Старые конфиги «Ночного режима» и PIR без поля targets продолжают работать по прежней адресации; после выбора реальных лент и сохранения используются выбранные слоты.
- **NimBLE и 4 ленты — экспериментально.** По умолчанию NimBLE-Arduino держит
  3 BLE-соединения; для 4 лимит поднят принудительно через
  `include/nim_override.h` (`CONFIG_BT_NIMBLE_MAX_CONNECTIONS=4`, host
  пересобирается с этим значением). Контроллер ESP32-S3 допускает до 6
  активностей, но **реальные 4 одновременные связи на стенде не проверялись**
  (есть только две ленты). Возможны отвалы, реконнекты и рост памяти при
  4 активных лентах. Если начнутся проблемы — вернитесь на 3 ленты
  (`STRIP_COUNT = 3`, шим не нужен: дефолт NimBLE как раз 3).
- Слоты 3/4 по умолчанию свободны (`00:00:…`); MAC назначается как обычно:
  `node N mac 3 <mac>` / `mac clear 3`.

- ESP-NOW по умолчанию без шифрования; включается общим ключом `espnow key` (см. «Шифрование ESP-NOW»); живой обмен с включённым шифрованием на стенде ещё не проверялся.
- Пароль Wi-Fi хранится в NVS шлюза зашифрованным (`wifi_pass_enc`: SHA-256-CTR + тег, ключ из MAC платы); это защита от простого дампа NVS, не полноценное flash/NVS-шифрование. Старый открытый ключ `wifi_pass` мигрирует при старте.
- **All-in-one (`ROLE_ALLINONE`, env `allinone`)**: шлюз и локальный узел BLE-лент на одной плате; собирается PlatformIO, host-тесты общие. Базово проверен на COM5 (2.8.0): Wi-Fi AP+STA + 2 BLE-ленты + ESP-NOW + веб + self-OTA работают одновременно; после сброса BLE-ленты подключаются ~15–20 с из-за пониженного BLE-скана. 4 ленты, шифрованный ESP-NOW и смена канала роутера ещё не проверялись — при отвалах смотреть heap/радио-сосуществование.
- Голос: в архив приложения модель Vosk не входит; нужен интернет для скачивания кнопкой или ручной путь/`LEDHUB_VOSK_MODEL`; альтернативные движки (GigaAM, Whisper) требуют отдельной интеграции.
- BLE-скан видит только рекламирующиеся ленты; уже подключённые не находятся.
- Строка `[STATUS]` шлюза печатает узлы под видом лент; приложение берёт
  реальные ленты из `status json` и на неё не опирается.
- LEDnetWF-ленты на стенде могут быть не подключены физически: состояние
  в интерфейсе при этом всё равно обновляется.
