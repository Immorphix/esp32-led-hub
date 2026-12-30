# Протоколы LED Hub (ESP32-S3)

Единая спецификация протоколов прошивки `firmware/` (gateway + node). Источник истины — код; этот документ сверён с ним.

## Оглавление

1. [ESP-NOW бинарный протокол](#1-esp-now-бинарный-протокол)
2. [Текстовый UART-протокол](#2-текстовый-uart-протокол)
3. [JSON статуса](#3-json-статуса)
4. [HTTP / WebSocket API](#4-http--websocket-api)
5. [NVS-ключи и совместимость версий](#5-nvs-ключи-и-совместимость-версий)
6. [Как проверяется контракт](#6-как-проверяется-контракт)

---

## 1. ESP-NOW бинарный протокол

Код: `firmware/src/proto/frame.h`, `firmware/src/proto/frame.cpp`, `firmware/src/config.h`.

### Константы

| Константа | Значение | Примечание |
|---|---:|---|
| `PROTO_VERSION` | `4` | `config.h`; `decode_frame` принимает только версию 4 |
| `FRAME_HEADER_SIZE` | `6` | байт |
| `FRAME_MAX_PAYLOAD` | `64` | байт |
| `FRAME_CRC_SIZE` | `2` | байт |
| `FRAME_MAX_SIZE` | `72` | 6 + 64 + 2 |
| `STRIP_COUNT` | `4` | макс. лент на узел / макс. адресуемых узлов в легаси-маршруте |
| `ESPNOW_CHANNEL` | `11` | `config.h` |
| `ESPNOW_MAX_NODES` | `8` | `config.h` |
| `ESPNOW_RETRIES` | `3` | `config.h` |

### Формат кадра

Все многобайтовые поля — little-endian.

| Смещение | Размер | Поле | Описание |
|---:|---:|---|---|
| 0 | 1 | `version` | `PROTO_VERSION = 4` |
| 1 | 1 | `type` | `MsgType` |
| 2 | 1 | `node` | id узла (0/контекстно-зависимо) |
| 3 | 2 | `seq` | последовательность, LE (`lo` в `[3]`, `hi` в `[4]`) |
| 5 | 1 | `len` | длина payload, `0..64` |
| 6 | `len` | `payload` | полезная нагрузка |
| 6+`len` | 2 | `crc16` | CRC16-CCITT, LE (`lo`, затем `hi`) |

### CRC16-CCITT

`crc16_ccitt(data, len)` (`frame.cpp`):

- init: `0xFFFF`
- poly: `0x1021` (битовая реализация, MSB-first)
- проверочное значение строки `"123456789"`: `0x29B1` (фиксируется тестом `test_frame.cpp`)
- в кадр записывается младший байт первым: `crc & 0xFF`, затем `crc >> 8`
- CRC считается по байтам `[version..payload]`, то есть по первым `FRAME_HEADER_SIZE + len` байтам.

### Кодирование / декодирование

- `encode_frame`: возвращает число записанных байт или `0`, если `len > 64` или не хватает буфера.
- `decode_frame`: возвращает `false` при `data == nullptr`, коротком буфере, `payloadLen > 64`, обрезанном кадре, несовпадении CRC. При успехе копирует поля в `Frame` (payload добивается нулями до 64) и возвращает `out.version == PROTO_VERSION` (то есть кадр другой версии декодируется в структуру, но функция возвращает `false`).
- `read_command_payload`: `true` только если `type == Command` и `len >= sizeof(CommandPayload)` (7); копирует 7 байт payload.
- `make_command(node, seq, cmd)`: формирует `Command` с `len = sizeof(CommandPayload)`.

### MsgType (`uint8_t`)

| Значение | Имя | Направление / смысл |
|---:|---|---|
| 1 | `Hello` | broadcast-поиск от мастера |
| 2 | `HelloAck` | ответ узла |
| 3 | `Command` | команда узлу |
| 4 | `Ack` | прикладное подтверждение |
| 5 | `Status` | состояние узла |
| 6 | `Event` | событие (кнопка и т.п.) |
| 7 | `BleDevice` | найденная BLE-лента (узел -> шлюз) |
| 8 | `SetStripMac` | назначить MAC ленты (шлюз -> узел) |
| 9 | `OtaBegin` | начало OTA |
| 10 | `OtaData` | блок OTA |
| 11 | `OtaEnd` | конец OTA |
| 12 | `OtaAck` | ответ узла на OTA |

### CmdKind (`uint8_t`)

| Значение | Имя | Полезные поля |
|---:|---|---|
| 1 | `Power` | `arg`: 0/1 |
| 2 | `Rgb` | `a=r`, `b=g`, `c=b` |
| 3 | `Bright` | `a`: яркость 0..100 |
| 4 | `Cct` | зарезервировано в протоколе (парсер UART его не выдаёт) |
| 5 | `Scan` | принудительный BLE-скан |
| 9 | `Ping` | |

### Payload-структуры (packed, `static_assert` в `frame.h`)

#### `CommandPayload` — 7 байт

| Поле | Тип | Описание |
|---|---|---|
| `strip` | `uint8_t` | `0` = обе/все, `1..STRIP_COUNT` = конкретная лента |
| `kind` | `CmdKind` (`uint8_t`) | тип команды |
| `a` | `uint8_t` | R / яркость / прочее по команде |
| `b` | `uint8_t` | G |
| `c` | `uint8_t` | B |
| `arg` | `uint16_t` | яркость или CCT (для `Power` шлюз передаёт 0/1) |

#### `WireStrip` — 12 байт

| Поле | Тип | Описание |
|---|---|---|
| `power` | `uint8_t` | 0/1 |
| `bright` | `uint8_t` | 0..100 |
| `r`,`g`,`b` | `uint8_t` | цвет |
| `ble` | `uint8_t` | 1 = BLE-лента реально подключена |
| `mac[6]` | `uint8_t[6]` | MAC BLE-ленты в порядке байт |

#### `StatusPayload` — 52 байта

| Поле | Тип | Описание |
|---|---|---|
| `strips[STRIP_COUNT]` | `WireStrip[4]` | 48 байт |
| `uptimeSec` | `uint32_t` | uptime узла; старые узлы могли не присылать хвост |

Константы: `STATUS_STRIPS_SIZE = 48`, `STATUS_PAYLOAD_SIZE = 52`.

#### `BleDevicePayload` — 31 байт

| Поле | Тип | Описание |
|---|---|---|
| `mac[6]` | `uint8_t[6]` | MAC найденного устройства |
| `rssi` | `int8_t` | RSSI |
| `name[24]` | `char[24]` | имя (нулевой терминатор обязателен по использованию) |

#### `SetMacPayload` — 7 байт

| Поле | Тип | Описание |
|---|---|---|
| `strip` | `uint8_t` | слот 1..`STRIP_COUNT` |
| `mac[6]` | `uint8_t[6]` | MAC ленты |

#### `OtaBeginPayload` — 36 байт

| Поле | Тип | Описание |
|---|---|---|
| `size` | `uint32_t` | размер прошивки в байтах |
| `sha256[32]` | `uint8_t[32]` | SHA-256 образа |

`static_assert` фиксируют размеры: `CommandPayload==7`, `WireStrip==12`, `StatusPayload==52`, `BleDevicePayload==31`, `SetMacPayload==7`, `OtaBeginPayload==36` (изменение layout требует bump `PROTO_VERSION`).

### Поведение OTA по протоколу (факт кода)

- Шлюз: `OtaBegin(size+sha256)` -> ждёт `OtaAck` -> шлёт `OtaData` чанками по 64 байта (seq увеличивается) -> ждёт `OtaAck` на каждый чанк -> `OtaEnd` (len=0) -> ждёт `OtaAck`. Таймаут ACK 500 мс, до 5 ретраев одного кадра (`abortGatewayOta("ack timeout")`).
- Узел: принимает OTA только от известного мастера (`memcmp` с `g_masterMacCopy`). На `OtaBegin` проверяет `len >= sizeof(OtaBeginPayload)`, готовит OTA-раздел и SHA-256 контекст. На `OtaData` проверяет seq (повтор предыдущего seq подтверждает ACK без повторной записи), пишет в OTA и обновляет hash. На `OtaEnd` сверяет размер и SHA-256; при несовпадении — `OtaAck` со статусом 6 и abort. Успех: `esp_ota_end` + `esp_ota_set_boot_partition` + ACK 0 + reboot через ~1500 мс.
- Статусы `OtaAck.payload[0]`: `0` = ok; на узле также используются `1` (нет активной OTA), `2` (неверные данные/seq), `3` (нет раздела), `4` (begin failed), `5` (write/hash/end/set_boot failed), `6` (size/hash mismatch на конце).

---

## 2. Текстовый UART-протокол

Код: `firmware/src/proto/serial_proto.cpp`, `firmware/src/proto/serial_proto.h`, обработчики `gateway/gateway.cpp` и `node/node.cpp`.

### Общие правила парсинга

- Одна строка без `\r/\n`; регистр команд не важен (ASCII lowercasing в копии буфера).
- Максимальная длина разбираемой строки: 159 символов (+ `\0`), буфер `160`.
- Ведущие пробелы игнорируются; хвостовые пробелы/табуляции в копии обрезаются.
- `wifi ...` и `web ...` парсятся по исходной строке (регистр и пробелы значения сохраняются). Для `espnow` и остальных команд используется lowercased копия.
- Пустая строка игнорируется. Неизвестная команда: шлюз/узел печатают `[ERR] неизвестная команда: <line>`; если строка начиналась с `wifi`, шлюз/узел печатают `[ERR] wifi: неверные параметры` (проверка в `main.cpp`).
- Маршрутизация — только явная:
  - `node <id> ...` (id 1..8) — префикс узла (`out.node`).
  - `<n> ...` где `n` = `1..STRIP_COUNT` — числовой префикс (`out.strip`). Это **легаси-адресация**: шлюз трактует такой `strip` без `node` как номер узла (`routeByStrip`).
  - Опционально после `node <id>` может идти номер ленты `1..STRIP_COUNT` (`node <id> <strip> ...`).

### Особенности значений

- `wifi ssid <value>` / `wifi pass <value>`: ровно **один** пробел после `ssid`/`pass` — разделитель; всё остальное (включая ведущие/хвостовые пробелы после этого разделителя) — часть значения. Значение копируется как есть (`copy_raw_value`).
- `web pass <value>` / `web token <value>`: значение копируется с обрезкой хвостовых пробелов/табов (`copy_trimmed_value`), регистр сохраняется.
- `espnow key <32hex>`: принимается 32 символа `[0-9a-f]` после lowercasing (то есть hex ввод регистронезависим).
- MAC: формат `xx:xx:xx:xx:xx:xx`, принимаются hex-цифры, нормализуется в нижний регистр.

### Команды (парсер)

| Команда | SerialKind | Аргументы / примечания |
|---|---|---|
| `on` | `On` | включить |
| `off` | `Off` | выключить |
| `red` / `green` / `blue` / `white` | `Rgb` | пресеты (255,0,0 / 0,255,0 / 0,0,255 / 255,255,255) |
| `rgb R G B` | `Rgb` | 3 целых числа, обрезаются в 0..255 |
| `bri N` / `bright N` | `Bright` | 0..100 (`clamp_int`) |
| `status` | `Status` | |
| `status json` | `StatusJson` | |
| `info` | `Info` | |
| `ping` | `Ping` | |
| `ver` / `version` | `Ver` | |
| `mode` / `mode alt` / `mode std` | `ModeToggle` / `ModeAlt` / `ModeStd` | распознаются парсером |
| `baud N` | `Baud` | `9600..MAX_BAUD` (2000000) |
| `scan` | `Scan` | |
| `mac` / `mac show` | `MacShow` | |
| `mac clear <slot>` | `MacClear` | slot `1..STRIP_COUNT`, без пробела после номера |
| `mac <slot> <mac>` | `MacSet` | slot `1..STRIP_COUNT` |
| `reboot` | `Reboot` | |
| `help` | `Help` | |
| `nodeid N` | `SetNodeId` | N `1..8` |
| `nodes` | `NodeList` | |
| `wifi ssid <ssid>` | `WifiSsid` | значение с сохранением регистра/пробелов |
| `wifi pass <pass>` | `WifiPass` | значение с сохранением регистра/пробелов |
| `wifi off` | `WifiOff` | |
| `wifi` / `wifi status` | `WifiStatus` | |
| `web` / `web status` | `WebStatus` | |
| `web pass <pass>` | `WebPass` | 8..63 printable ASCII (`0x21..0x7E`), проверяется в handler |
| `web token <token>` | `WebToken` | 8..32 символа `A-Za-z0-9_-`; пустой token после `web token` трактуется как статус |
| `espnow` / `espnow status` / `espnow key` | `EspNowStatus` | |
| `espnow key gen` | `EspNowKeyGen` | |
| `espnow key clear` | `EspNowKeyClear` | |
| `espnow key <32hex>` | `EspNowKeySet` | |

### Примеры

```text
on
rgb 255 120 0
bri 60
1 on                          # легаси: узел 1 (strip-prefix без node)
node 1 2 rgb 0 255 0          # узел 1, лента 2
node 2 off                    # узел 2, обе ленты
status json
nodes
wifi ssid My Net 2.4
wifi pass  p@ss word          # значение начинается с пробела + "p@ss word"
web pass MySecretPass123
web token Abcdef12_token-34
espnow key gen
node 1 mac 2 aa:bb:cc:dd:ee:ff
node 1 mac clear 2
scan
```

### Ответы / префиксы

| Префикс | Значение |
|---|---|
| `[OK] ...` | команда выполнена (`power/rgb/bri/mac/mac clear/scan/nodeid/baud`) |
| `[ERR] ...` | ошибка валидации/выполнения |
| `[STATUS] ...` | текстовый статус (gateway: сводка по узлам) |
| `[READY] ...` | загрузка завершена (`gateway`/`node` в `setup`) |
| `[PONG]` | ответ на `ping` |
| `[VERSION] ...` | ответ на `ver/version` |
| `[WIFI] ...` | состояние/действия Wi-Fi |
| `[WEB] ...` | веб-секреты/статус |
| `[ESPNOW] ...` | статус/ключ ESP-NOW |
| `[NODES] ...` | список/счётчик узлов |
| `[MAC] ...` | MAC-операции/вывод |
| `[FOUND] ...` | BLE-устройство найдено (`device <mac> <rssi> <name>`) |
| `[SCAN] ...` | запуск сканирования |
| `[BUTTON] ...` | события кнопки (лог) |
| `[OTA] ...` | прогресс/ошибки OTA |
| `[INFO] ...` | системная информация шлюза |
| `[AP] ...` | SoftAP (пароль/адрес) |
| `[BAUD] ...` | смена скорости на узле |
| `[REBOOT] ...` | перезагрузка |
| `[HELP] ...` | справка |

### Различия gateway / node

| Аспект | Gateway (`ROLE_GATEWAY`) | Node (`ROLE_NODE`) |
|---|---|---|
| `on/off/rgb/bri` | Маршрутизирует в ESP-NOW. `node <id> ...` -> конкретный узел; без `node` и `strip==0` -> broadcast всем online; без `node` и `strip=1..4` -> узел с этим id (легаси). | Применяет локально к своим лентам (`applyLocal`), печатает `[OK] ...`. |
| `status` | `[STATUS] node <id>: ONLINE/OFFLINE (BLE x/4, rssi N) ...` или `no nodes`. | Отправляет `Status` мастеру + печатает локальные строки `Лента #N: ONLINE/OFFLINE r=... g=... b=... bri=...`. |
| `status json` | Печатает JSON статуса шлюза (см. раздел 3). | То же, что `status` (не JSON): отправка мастеру + локальный текст. |
| `info` | Печатает `[INFO] FW=... Chip=... Mode=ALT Uptime=... Heap=... AP=... IP=... stations=... http=... sta=... sta_ip=... ch=... rssi=...`. | Не обрабатывается (молча игнорируется; парсер команду распознаёт). |
| `nodes` | Список реестра: count/online + строки по узлам. | `[NODES] локальный узел id=%u`. |
| `scan` | Рассылает `CmdKind::Scan` online-узлам (всем или конкретному), печатает `[SCAN] nodes=N`. | Локальный BLE-скан: `[SCAN] Принудительный поиск запущен` + `[OK] scan`. |
| `mac show` | Показывает MAC лент по известным узлам из реестра. | Показывает локальные MAC слотов. |
| `mac <slot> <mac>` | Требует явный `node N ...`; шлёт `SetStripMac` узлу. Без `node` -> `[ERR] mac: node N mac S <mac>`. | Локально привязывает слот (`cmd.strip` или по умолчанию 1). |
| `mac clear <slot>` | Требует `node N ...`; шлёт нулевой MAC узлу. | Локально очищает слот, отправляет статус мастеру. |
| `wifi ...` | Поддерживается (NVS + подключение/отключение STA). | `[ERR] wifi: только на шлюзе`. |
| `web ...` | Поддерживается (NVS, reboot для применения). | `[ERR] web: только на шлюзе`. |
| `espnow ...` | Поддерживается (NVS, reboot для применения). | Поддерживается (NVS, reboot для применения). |
| `nodeid N` | Не обрабатывается (молча). | Сохраняет `node_id` в NVS, обновляет runtime. |
| `baud N` | Не обрабатывается (молча). | Сохраняет `baud` в NVS и переключает UART (`Serial.updateBaudRate`). |
| `mode/mode alt/mode std` | Не обрабатывается (молча). | `[ERR] mode: не поддерживается в этой прошивке`. |
| `help` | Показывает gateway-набор команд. | Показывает node-набор команд. |

Примечание: «молча» = парсер принимает команду, но в `switch` обработчика роли нет case (попадание в `default: break;` без ответа).

---

## 3. JSON статуса

Код: `firmware/src/proto/status_json.h`, `firmware/src/proto/status_json.cpp`.

Функция: `format_gateway_status_json(out, cap, registry, baud, nowMs, heap, mode, staIp)`.
- `mode` по умолчанию используется как `"ALT"` при `nullptr` (шлюз передаёт `"ALT"`).
- `sta_ip` по умолчанию `""` при `nullptr`.
- Буфер обрезается безопасно (`snprintf`, `written_len`).

### Формат

```json
{
  "type": "status",
  "role": "gateway",
  "fw": "2.8.0",
  "mode": "ALT",
  "baud": 115200,
  "uptime": 123,
  "heap": 234567,
  "sta_ip": "192.168.1.50",
  "nodes": [
    {
      "id": 1,
      "mac": "AA:BB:CC:DD:EE:FF",
      "rssi": -40,
      "fw": "2.8.0",
      "online": true,
      "uptime": 120,
      "hasStatus": true,
      "lastStatusAge": 500,
      "strips": [
        {
          "id": 1,
          "power": true,
          "ble": true,
          "bleMac": "11:22:33:44:55:66",
          "bright": 100,
          "r": 255,
          "g": 190,
          "b": 110
        }
      ]
    }
  ],
  "strips": [
    {
      "id": 1,
      "mac": "AA:BB:CC:DD:EE:FF",
      "online": true,
      "rssi": -40,
      "power": true,
      "ble": true,
      "bleMac": "11:22:33:44:55:66",
      "r": 255,
      "g": 190,
      "b": 110,
      "bright": 100
    }
  ]
}
```

Поля:

- Верхний уровень: `type`, `role`, `fw`, `mode`, `baud`, `uptime` (сек, `nowMs/1000`), `heap`, `sta_ip`, `nodes[]`, `strips[]`.
- `nodes[]`: `id`, `mac` (MAC узла), `rssi`, `fw`, `online`, `uptime` (из последнего статуса узла, сек), `hasStatus`, `lastStatusAge` (мс с последнего статуса, 0 если статуса не было), `strips[]` (`STRIP_COUNT` элементов, `id` 1..4).
- `nodes[].strips[]`: `id`, `power`, `ble`, `bleMac`, `bright`, `r`, `g`, `b`. Если `hasStatus == false`, значения обнуляются (power/bright/r/g/b = 0/false), но `bleMac` всё равно берётся из `strip.mac` текущей структуры (для отсутствующего статуса это нули).
- Совместимый `strips[]` (корень): всегда `STRIP_COUNT` элементов (`id` 1..4). Элемент `i` — агрегат **узла `i+1`**, берётся `strip0` его статуса (`node->status.strips[0]`), а `mac/rssi/online` — данные узла. Если узла нет или нет статуса — нули/false. Это слой совместимости со старым парсером (узлы 1..4 как «полосы»).

---

## 4. HTTP / WebSocket API

Код: `firmware/src/web/web_server.h`, `firmware/src/web/web_server.cpp`, `firmware/src/web/web_page.h`, `firmware/src/config.h`.

Доступно только в сборке `ROLE_GATEWAY`.

### Общие свойства

- Сервер: `esp_http_server`, порт `WEB_PORT = 80`.
- Конфиг: `max_uri_handlers = 6`, `stack_size = 8192`, `lru_purge_enable = true`.
- Очередь веб-команд: `WEB_COMMAND_QUEUE_LEN = 8`.
- Размер JSON статуса: `WEB_STATUS_JSON_MAX = 8192`.
- Аутентификация: заголовок `X-LEDHub-Token: <token>` (constant-time сравнение). Токен хранится в NVS (`web_token`). Query-параметр токена **не** принимается.
- Для защищённых endpoint при неверном/отсутствующем токене: `403 {"ok":false,"error":"bad token"}`.
- Старт: `webBegin()` монтирует SPIFFS (`SPIFFS.begin(true)`), создаёт очередь/мьютекс, регистрирует handlers.

### Endpoints

| Метод | Путь | Auth | Описание |
|---|---|---:|---|
| `GET` | `/` | нет | HTML-страница. Плейсхолдер `__LEDHUB_TOKEN__` в `WEB_PAGE_HTML` заменяется на текущий токен (chunked response). |
| `GET` | `/api/state` | да | Текущее состояние JSON (`application/json`, тело = последний JSON из `webSetStatusJson`). |
| `GET` | `/api/cmd` | да | Выполнить команду (параметры в query). |
| `GET` | `/ws` | нет (upgrade WS) | WebSocket endpoint. Сервер читает входящие фреймы (до 128 байт полезной нагрузки игнорирует) и рассылает статус JSON всем WS-клиентам при `webSetStatusJson()`. |
| `POST` | `/api/ota` | да | Загрузка OTA-бинарника узла в SPIFFS (`/node.ota`). |
| `POST` | `/api/ota/start` | да | Запуск OTA на узел. |

### `GET /api/cmd` (query)

| Параметр | Обяз. | Значение |
|---|---:|---|
| `node` | да | `1..8` или `all` (`all` = все online-узлы) |
| `strip` | нет | `0..STRIP_COUNT` (по умолчанию 0) |
| `action` | да | `on`, `off`, `bri`, `rgb` |
| `value` | для `bri` | `0..100` |
| `r`,`g`,`b` | для `rgb` | `0..255` (по умолчанию 0, если не переданы) |

Ответы:
- успех: `200 {"ok":true}`
- ошибки: `400` (`query required`, `node required`, `node 1..8|all`, `strip 0..4`, `action required`, `value required`, `value 0..100`, `r/g/b 0..255`, `action on|off|bri|rgb`)
- очередь переполнена: `503 {"ok":false,"error":"busy"}`

Команда кладётся в очередь и выполняется в `webPoll()`; для `node=all` отправляется всем online-узлам из реестра.

### `POST /api/ota`

- Тело: сырой бинарник прошивки узла (`application/octet-stream`).
- Ограничения: `Content-Length > 0`, `<= 3_500_000` байт (3.5 МБ), должно хватить места в SPIFFS.
- Существующий `/node.ota` удаляется перед записью.
- Ответ успеха: `200 {"ok":true,"size":<bytes>}`
- Ошибки: `400 empty body` / `recv failed`, `403 bad token`, `413 max 3.5MB`, `500 spiffs open` / `write failed`, `507 not enough spiffs space`.

### `POST /api/ota/start?node=N`

- `node` обязателен, `1..8`.
- Стартует только если OTA не активна, файл `/node.ota` есть и узел online.
- Ответ успеха: `200 {"ok":true}`
- Ошибка: `409 {"ok":false,"error":"ota busy, node offline or no file"}` (а также 400/403 при плохом запросе/токене).

### WebSocket `/ws`

- Регистрируется как `is_websocket = true`, `handle_ws_control_frames = false`.
- Входящие данные сервер дренирует (полезная нагрузка до 128 байт за раз), команды через WS не обрабатываются.
- Статусные push-сообщения: текстовый JSON, рассылается из `webSetStatusJson()` всем клиентам с `httpd_ws_get_fd_info(...) == HTTPD_WS_CLIENT_WEBSOCKET`.

---

## 5. NVS-ключи и совместимость версий

Код: `main.cpp`, `gateway/gateway.cpp`, `node/node.cpp`, `app/common.cpp`. Namespace `Preferences`: `"ledhub"`.

| Ключ | Тип | Кто пишет/читает | Назначение |
|---|---|---|---|
| `baud` | `UInt` | main (read/write), node (write) | Скорость UART. Дефолт `DEFAULT_BAUD=115200`. При зажатой кнопке BOOT на старте main сбрасывает на 115200. |
| `espnow_key` | `String` | main (read), gateway/node (write/remove) | ESP-NOW ключ (32 hex символа). Пусто/невалидно = шифрование выкл. Применяется после reboot. |
| `node_id` | `UChar` | node (read/write) | ID узла, дефолт 1, диапазон 1..8. |
| `wifi_ssid` | `String` | gateway | SSID STA. |
| `wifi_pass_enc` | `String` | gateway | Зашифрованный пароль STA (`wifi_pass::encrypt`, SHA-256-CTR + тег, ключ из MAC платы). |
| `wifi_pass` | `String` (legacy) | gateway (read/migrate/remove) | Старый открытый пароль; при наличии мигрируется в `wifi_pass_enc` и удаляется. |
| `ap_pass` | `String` | gateway | Пароль SoftAP (генерируется, если < 8 символов). |
| `web_token` | `String` | gateway | Токен веб-API (генерируется, если < 8 символов). |
| `node_mac_1`..`node_mac_8` | `String` | gateway | Статический MAC-fallback узлов (`AA:BB:CC:DD:EE:FF`), чтобы показывать known offline после перезагрузки. |

### Совместимость

- `PROTO_VERSION = 4` (`config.h`) — жёстко проверяется в `decode_frame()`; кадры другой версии отклоняются.
- Размеры `WireStrip`/`StatusPayload`/`OtaBeginPayload` и др. зафиксированы `static_assert`; изменение layout требует bump версии.
- OTA: новый узел ожидает `OtaBeginPayload` с SHA-256 (36 байт) и проверяет hash/size; старый узел может игнорировать хвост begin, но **новый узел требует новый шлюз**. Безопасный порядок обновления: **сначала шлюз, потом узлы** (см. `docs/DEVELOPER.md`, раздел «OTA узлов через Wi-Fi шлюза»).
- Web API: токен только в заголовке `X-LEDHub-Token` (query не принимается).
- Wi-Fi пароль в NVS хранится в зашифрованном виде (`wifi_pass_enc`); это защита от простого дампа NVS, не полноценное flash/NVS-шифрование (см. README/DEVELOPER).
- ESP-NOW шифрование (PMK+LMK) опционально, ключ общий на шлюзе и узлах; broadcast `Hello` остаётся незашифрованным; узел принимает кадры только от известного MAC мастера (до знакомства — только `Hello`), шлюз игнорирует `Status`/`BleDevice` от неизвестных MAC.

---

## 6. Как проверяется контракт

Host-тесты (без Arduino/ESP-IDF, платформа `native`): `firmware/test/test_*/` (5 сьютов, 90 тестов).

| Файл/сьют | Что проверяет |
|---|---|
| `test_host/` (`test_frame.cpp`, `test_serial_proto.cpp`, `test_status_json.cpp`, `test_registry.cpp`) | CRC16-CCITT (`0x29B1`), encode/decode, парсинг UART-команд (регистр, `node`/strip, wifi/web trim, espnow key), JSON статуса (`nodes[]` + `strips[]`), реестр узлов (HELLO/Status, seq-wrap, таймауты). |
| `test_ota/` | Чистые OTA state machine: отправитель шлюза (ACK/ретраи/прогресс/таймаут) и приёмник узла (seq, дубликаты, размер/hash, reboot-window). |
| `test_wifi_pass/` | Формат и крипто Wi-Fi blob (`wifi_pass_core`): roundtrip, теги, версия, hex, границы. |
| `test_web_query/` | Разбор query `/api/cmd` (`parse_cmd_query`): действия, ошибки, приоритеты, clamp. |
| `test_lednetwf/` | Пакеты LEDnetWF (power/color alt/legacy), checksum, scale, MAC-хелперы. |

Конфигурация: `firmware/platformio.ini`, env `[env:native]` (`platform = native`, `test_build_src = yes`).

Запуск:

```bash
cd firmware
pio test -e native
```

Дополнительно константы протокола (`PROTO_VERSION`, `STRIP_COUNT`, лимит узлов, размеры кадра/payload, enum'ы) сверяются с `docs/protocol_manifest.json`: `python tools/gen_protocol_manifest.py --check` (этот же тест входит в pytest — `tests/test_protocol_manifest.py`).

---

## 7. Режим all-in-one (`ROLE_ALLINONE`)

Один бинарь (`pio run -e allinone`) объединяет шлюз и локальный узел на одной плате:

- Локальный узел имеет `id = node_id` из NVS (по умолчанию 1; меняется `nodeid N`), синтетический MAC `02:4C:45:44:48:55` и 4 локальные BLE-ленты. В JSON статуса он выглядит как обычный узел `nodes[]` (и попадает в `strips[]` для id 1..4, если id ≤ 4).
- UART: `node <id> ...` → локально при `id == local_id`, иначе ESP-NOW; без префикса `on/off/rgb/bri` → локальные ленты + все online внешние узлы; числовой префикс `1..4` без `node` → локальный слот; `scan` → локальный BLE-скан (+ внешние узлы); `node <local> mac S <mac>` / `node <local> mac clear S` → локальные MAC; `nodeid N`, `baud N`, `mode` обрабатываются локально; `wifi/web/espnow` — как у шлюза.
- HTTP: `/api/cmd` с `node=<local_id>` или `node=all` применяет команды локально; `/api/ota` + `/api/ota/start?node=<local_id>` — self-OTA локальной платы (образ из `/node.ota`, SHA-256, reboot через ~1.5 с); внешние узлы — по ESP-NOW. Self-OTA и OTA внешнего узла не запускаются одновременно; на время активной OTA/ожидания перезагрузки `/api/ota` отвечает `409 {"ok":false,"error":"ota busy"}`.
- Отличия от gateway-only: локальный узел всегда online в реестре, `node_mac_<local_id>` в NVS не сохраняется, `nodeid`/`baud`/`mode` не игнорируются; кнопка управляет локальными лентами, LED показывает online локальных лент.
