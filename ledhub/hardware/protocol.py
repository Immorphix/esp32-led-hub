"""Текстовый протокол платы: чистые функции без serial и UI.

Формирование исходящих строк и разбор входящих в события. Слой hardware/link
отвечает только за ввод-вывод, слой приложения — за реакцию на события.
"""

from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]

STATUS_PREFIX = "[STATUS]"
STATUS_ONLINE_1 = "#1: ONLINE"
STATUS_ONLINE_2 = "#2: ONLINE"

DEVICE_MARKERS = ("[SCAN]", "[MAC]", "[INFO]", "[PONG]", "[BLE]")
FOUND_MARKER = "[FOUND]"
JSON_TYPE_MARKER = '"type"'

BUTTON_ON = "-> [BUTTON] Нажатие: подсветка ВКЛ"
BUTTON_OFF = "-> [BUTTON] Нажатие: подсветка ВЫКЛ"


@dataclass(frozen=True)
class BoardEvent:
    """Событие от платы. kind задаёт смысл, остальные поля зависят от него."""

    kind: str  # found | devices_log | status | button_on | button_off | raw
    text: str = ""
    mac: str = ""
    rssi: int | None = None
    name: str = ""
    strip1_online: bool = False
    strip2_online: bool = False


def scale_channels(rgb: RGB, brightness: int) -> RGB:
    """Каналы, умноженные на яркость в процентах (как в прошивке и старом UI)."""
    brightness = max(0, min(100, int(brightness)))
    return tuple(int(channel * brightness / 100.0) for channel in rgb)  # type: ignore[return-value]


def format_power(prefix: str, on: bool) -> str:
    return f"{prefix}{'on' if on else 'off'}"


def format_rgb(prefix: str, rgb: RGB, brightness: int = 100) -> str:
    r, g, b = scale_channels(rgb, brightness)
    return f"{prefix}rgb {r} {g} {b}"


def needs_board_log(line: str) -> bool:
    """Старый код писал каждую непустую строку кроме [STATUS] в BOARD-лог."""
    return bool(line.strip()) and not line.startswith(STATUS_PREFIX)


def parse_line(line: str) -> tuple[BoardEvent, ...]:
    """Разбирает одну строку от платы в список событий (возможен не один)."""
    events: list[BoardEvent] = []

    if line.startswith(FOUND_MARKER):
        parts = line.split()
        found = len(parts) >= 4
        if found:
            mac = parts[2]
            try:
                rssi: int | None = int(parts[3])
            except ValueError:
                rssi = None
            name = " ".join(parts[4:]) or ""
            events.append(BoardEvent("found", text=line, mac=mac, rssi=rssi, name=name))
        events.append(BoardEvent("devices_log", text=line))
        events.append(BoardEvent("raw", text=line))
        return tuple(events)

    if line.startswith(DEVICE_MARKERS):
        events.append(BoardEvent("devices_log", text=line))
        events.append(BoardEvent("raw", text=line))
        return tuple(events)

    if line.lstrip().startswith("{") and JSON_TYPE_MARKER in line:
        events.append(BoardEvent("devices_log", text=line))
        events.append(BoardEvent("raw", text=line))
        return tuple(events)

    if line.startswith(STATUS_PREFIX):
        events.append(BoardEvent(
            "status",
            text=line,
            strip1_online=STATUS_ONLINE_1 in line,
            strip2_online=STATUS_ONLINE_2 in line,
        ))
        events.append(BoardEvent("devices_log", text=line))
        return tuple(events)

    if BUTTON_ON in line:
        events.append(BoardEvent("button_on", text=line))
        return tuple(events)

    if BUTTON_OFF in line:
        events.append(BoardEvent("button_off", text=line))
        return tuple(events)

    events.append(BoardEvent("raw", text=line))
    return tuple(events)
