# ESP32-S3 LED Hub 2.0

Управление BLE-лентами LEDnetWF через ESP32-S3: шлюз + узлы по ESP-NOW,
веб-мастер на шлюзе и настольное приложение на PySide6.

- **Шлюз** (`gateway`, COM7) — USB-протокол, SoftAP, ESP-NOW и веб-сервер.
- **Узлы** (`node`, COM5/COM6) — BLE-ленты и ESP-NOW. Прошивка у всех узлов
  одинаковая, различается только `node_id` в NVS.
- **Веб-мастер** — тёмная страница на `esp_http_server`, доступна по SoftAP
  `LED-Hub` и, если настроен Wi-Fi, по домашней сети.
- **Приложение** — `python -m ledhub` (PySide6), работает по USB без сети.

## Что умеет

- Несколько узлов, на каждом до двух BLE-лент LEDnetWF.
- Автопоиск узлов: шлюз рассылает `HELLO`, узел отвечает `HELLO_ACK`
  (MAC, прошивка, число лент); offline через 6 с.
- Прикладной ACK и 3 ретрая команд; дедуп статусов.
- Узлы сами находят канал шлюза: если роутер сменил канал, узел пересканирует
  эфир и вернётся к мастеру.
- Веб-управление: питание, цвет, яркость по каждому узлу и ленте.
- Настольное приложение: управление, сценарии, порты и названия лент.

## Архитектура

```text
                 USB (COM7)                ESP-NOW (2.4 ГГц)
  ПК ──────────────────────────── gateway ──────────────────── node 1 ── BLE ── лента 1/2
   │                               │  SoftAP LED-Hub                node 2 ── BLE ── лента 1/2
   │                               └─ HTTP /  (веб-мастер)
   └─ python -m ledhub (COM7)
```

- Шлюз и узлы общаются кадрами `version, type, node, seq, len, payload, CRC16`.
- Команда `1 on`/`2 rgb …` адресует узел и применяется к обеим его лентам;
  конкретная лента — `node <id> <strip> …`.
- `rgb` — базовый цвет, `bri` — яркость; масштабирование делает прошивка
  (один раз).

## Быстрый старт: настольное приложение (USB)

1. Python 3.12 и зависимости:

   ```powershell
   python -m pip install -r requirements.txt
   ```

2. Подключить шлюз по USB (COM7, CH343) и запустить:

   ```powershell
   cd D:\RGB
   python -m ledhub
   ```

3. Приложение само найдёт порт и скорость (921600). Порт/baud можно задать
   во вкладке «Устройства»; они сохраняются в `led_hub_config.json`.

Вкладки: **Управление**, **Сценарии**, **Устройства**. Голос и анимации
fade/cycle/motion в Qt пока не перенесены.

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
```

Прошивка через esptool (надёжнее, чем `pio upload` на 460800 — он может зависнуть):

```powershell
$env:PYTHONIOENCODING='utf-8'
python -m esptool --chip esp32s3 --port COM7 --baud 115200 `
  --before default-reset --after hard-reset write-flash -z `
  --flash-mode dio --flash-freq 80m --flash-size detect `
  0x0  .pio\build\gateway\bootloader.bin `
  0x8000 .pio\build\gateway\partitions.bin `
  0xe000 $env:USERPROFILE\.platformio\packages\framework-arduinoespressif32\tools\partitions\boot_app0.bin `
  0x20000 .pio\build\gateway\firmware.bin
```

Для узлов те же адреса, но путь `.pio\build\node` и порт `COM5` или `COM6`:
`--port COM5` вместо `--port COM7`, а в путях `.pio\build\gateway` → `.pio\build\node`.
Готовые архивы `ledhub-2.0.0-gateway.zip` и `ledhub-2.0.0-node.zip` лежат
в GitHub Releases — внутри те же четыре `.bin` и адреса выше.

После прошивки раздайте узлам номера (шлюз должен быть запущен):

Шлюз должен быть запитан, узлы — подключены по USB; `nodeid` — от 1 до 8.

```powershell
python tools\provision.py --node COM5=1 --node COM6=2 --gateway COM7
```

Проверка: на шлюзе `nodes` — оба узла должны быть `ONLINE`.

Если Wi-Fi ещё не настроен, веб-мастер уже работает через SoftAP: подключитесь к `LED-Hub` (пароль `ledhub12345`) и откройте `http://192.168.4.1/`. STA нужен только для доступа из домашней сети.

### Wi-Fi для веб-мастера (необязательно)

Нужна сеть **2,4 ГГц** (ESP32 не умеет 5 ГГц), WPA2/WPA2-WPA3.
SSID и пароль вводятся локально; пароль не пишется в чат/логи:

```powershell
python tools\set_wifi.py --port COM7 --ssid ИМЯ_СЕТИ
```

Скрипт попросит пароль, отправит его в шлюз и покажет строку:

```text
[WIFI] connected ssid=... ip=192.168.0.136 ch=11 rssi=-21
```

Отключить Wi-Fi: `python tools\set_wifi.py --port COM7 --off`.
Статус: `python tools\set_wifi.py --port COM7 --status`.

### Как найти адрес шлюза

IP выдаёт роутер по DHCP и он может измениться после перезагрузки — это нормально.
Способы узнать текущий адрес:

1. **Со страницы по SoftAP:** подключитесь к Wi-Fi `LED-Hub` (пароль
   `ledhub12345`), откройте `http://192.168.4.1/` — в шапке будет `LAN <ip>`
   (адрес в домашней сети).
2. **По serial:** команда `info` печатает `sta_ip=...`, команда `wifi` —
   `[WIFI] status=... ip=...`.
3. **В роутере:** список клиентов DHCP/DHCP Client List; ищите шлюз по MAC
   или имени.
4. **В логе при настройке:** `set_wifi.py` печатает `[WIFI] connected ... ip=...`.

Открывайте `http://<ip>/` с любого устройства домашней сети. Если шлюз не
подключён к Wi-Fi, веб-мастер доступен только через `http://192.168.4.1/`.

## Веб-мастер

- SoftAP: `LED-Hub`, пароль `ledhub12345`, адрес `192.168.4.1`.
- Страница: статус, RSSI, прошивка, uptime, управление каждой лентой.
- API: `GET /api/state` — JSON, `GET /api/cmd` — команды с токеном
  (токен уже в странице). Обновление раз в секунду (WebSocket пока нет).
- Канал SoftAP следует за STA: если шлюз подключён к роутеру, AP и ESP-NOW
  живут на канале роутера.

## Протокол шлюза (USB)

```text
on / off / rgb R G B / bri 0..100   команда выбранной ленте
1 on, 2 rgb R G B                   узел 1/2 (обе его ленты)
node 1 2 rgb R G B                  узел 1, лента 2
bri 50                              обе ленты всех узлов
status / status json                состояние и JSON
nodes                               таблица узлов (MAC, RSSI, fw, ONLINE)
nodeid N                            записать id узла в NVS (1..8)
wifi ssid <ssid> / wifi pass <pw>   настройки STA (только шлюз)
wifi / wifi off                     статус / отключить и стереть сеть
info                                FW, чип, AP, STA IP, канал, heap
baud 921600                          скорость UART (NVS)
scan / mac / mac 1 <mac>            BLE-ленты
ping / ver / reboot / help
```

Ответы: `[STATUS]`, `[READY]`, `[NODES]`, `[WIFI]`, `[OK]`, `[ERR]`.

## Структура репозитория

```text
ledhub/                 Python-ядро и Qt-оболочка
  app.py                связка команд, голоса и событий
  config.py             AppConfig, сцены, конфиг
  hardware/             protocol, ports, SerialLink
  voice/nlu.py          разбор фраз
  domain/               StripState, сцены
  ui/qt/                PySide6-окно и вкладки
firmware/src/           прошивка gateway/node (PlatformIO)
  proto/ net/ led/ web/
tools/                  provision.py, set_wifi.py
tests/                  131 тест (pytest)
led_hub.py              старый Tk-клиент (legacy)
RELEASE_NOTES_v2.0.0.md
```

## Ограничения 2.0

- WebSocket ещё нет — веб-страница опрашивает `/api/state` раз в секунду.
- ESP-NOW без шифрования; OTA и статический MAC fallback не реализованы.
- Голос и анимации в Qt не перенесены (работают в legacy Tk-`led_hub.py`).
- LEDnetWF-ленты на стенде могут быть не подключены физически: состояние
  в интерфейсе при этом всё равно обновляется.
