"""Characterization-тест протокола: новый parse_line против старого."""

from types import SimpleNamespace

import pytest

pytest.importorskip("vosk")
pytest.importorskip("pyaudio")

import legacy_led_hub as led_hub  # noqa: E402
from ledhub.hardware import protocol  # noqa: E402

LINES = [
    "[STATUS] Лента #1: ONLINE | Лента #2: ONLINE | Протокол: ALT | RSSI: -50/-60 | Яркость: 100%/80%",
    "[STATUS] Лента #1: OFFLINE | Лента #2: ONLINE | Протокол: STD | RSSI: -127/-60 | Яркость: 10%/20%",
    "[FOUND] device aa:bb:cc:dd:ee:ff -70 LEDnet Strip",
    "[FOUND] broken line",
    "[SCAN] Принудительный поиск запущен",
    "[MAC] #1=AA:BB:CC:DD:EE:FF #2=11:22:33:44:55:66",
    "[INFO] FW=1.3.0 Chip=ESP32-S3 Mode=ALT Baud=921600 Uptime=10 Heap=100000",
    "[PONG]",
    "[BLE] connected #1",
    '{"type":"status","fw":"1.3.0","strips":[]}',
    "-> [BUTTON] Нажатие: подсветка ВКЛ",
    "-> [BUTTON] Нажатие: подсветка ВЫКЛ",
    "-> Питание ВКЛ (цель: ОБЕ)",
    "",
    "мусор",
]


class FakeRoot:
    def after(self, _delay, func, *args):
        func(*args)


class FakeGUI(led_hub.LEDHubGUI):
    def __init__(self):
        self.calls = []
        self.strip_states = [{"power": False}, {"power": False}]
        self.root = FakeRoot()

    def _devices_log(self, text):
        self.calls.append(("devices_log", text))

    def log(self, message):
        self.calls.append(("raw", message))

    def _on_found_device(self, mac, rssi=None, name=""):
        self.calls.append(("found", mac, rssi, name))

    def update_status_ui(self, s1, s2):
        self.calls.append(("status", s1, s2))

    def restore_manual_states(self):
        self.calls.append(("button_on",))

    def on_target_changed(self, *args):
        self.calls.append(("button_off",))

    def cancel_motion_anim(self):
        pass

    def cancel_voice_anim(self):
        pass

    def cancel_fade(self):
        pass


def old_events(fake):
    result = []
    for call in fake.calls:
        if call[0] == "raw" and call[1].startswith("\U0001F518"):
            # Старый код писал свой текст про кнопку; новое событие несёт только факт.
            continue
        result.append(call)
    return result


def new_events(line):
    result = []
    for event in protocol.parse_line(line):
        if event.kind == "found":
            result.append(("found", event.mac, event.rssi, event.name))
        elif event.kind == "devices_log":
            result.append(("devices_log", event.text))
        elif event.kind == "status":
            result.append((
                "status",
                "ONLINE" if event.strip1_online else "OFFLINE",
                "ONLINE" if event.strip2_online else "OFFLINE",
            ))
        elif event.kind == "raw":
            result.append(("raw", event.text))
        else:
            result.append((event.kind,))
    return result


@pytest.mark.parametrize("line", LINES)
def test_parse_line_matches_old(line, monkeypatch):
    monkeypatch.setattr(led_hub, "debug_log", lambda *a, **k: None)
    fake = FakeGUI()
    fake.parse_line(line)
    assert new_events(line) == old_events(fake), f"line={line!r}"


def test_scale_and_format():
    assert protocol.scale_channels((255, 128, 0), 50) == (127, 64, 0)
    assert protocol.format_power("1 ", True) == "1 on"
    assert protocol.format_rgb("", (255, 100, 0), 50) == "rgb 127 50 0"
