"""Characterization-тест выбора порта: новый модуль против старого кода."""

from types import SimpleNamespace

import pytest

pytest.importorskip("vosk")
pytest.importorskip("pyaudio")

import legacy_led_hub as led_hub  # noqa: E402
from ledhub.hardware import ports as portlib  # noqa: E402

PORT_CASES = [
    SimpleNamespace(device="COM3", description="USB JTAG/serial debug unit", manufacturer="Espressif", product="ESP32-S3", vid=0x303A, pid=0x1001),
    SimpleNamespace(device="COM3", description="USB-SERIAL CH340", manufacturer="wch.cn", product="", vid=0x1A86, pid=0x7523),
    SimpleNamespace(device="COM4", description="Bluetooth Serial Port", manufacturer="Microsoft", product="", vid=0x0000, pid=0x0000),
    SimpleNamespace(device="COM1", description="Communications Port", manufacturer="", product="", vid=None, pid=None),
    SimpleNamespace(device="COM8", description="CP2102 USB to UART Bridge", manufacturer="Silicon Labs", product="CP2102", vid=0x10C4, pid=0xEA60),
    SimpleNamespace(device="COM12", description="ESP32-S3 CDC device", manufacturer="", product="", vid=0x1234, pid=0x5678),
    SimpleNamespace(device="COM13", description="", manufacturer="", product="", vid=None, pid=None),
]


@pytest.mark.parametrize("port", PORT_CASES, ids=[p.device for p in PORT_CASES])
def test_port_score_matches_old(port):
    old = led_hub.LEDHubGUI._port_score(port)
    new = portlib.port_score(
        portlib.PortInfo(
            device=port.device,
            description=port.description,
            manufacturer=port.manufacturer,
            product=port.product,
            vid=port.vid,
            pid=port.pid,
        )
    )
    assert new == old


def _as_port_info(port):
    return portlib.PortInfo(
        device=port.device,
        description=port.description,
        manufacturer=port.manufacturer,
        product=port.product,
        vid=port.vid,
        pid=port.pid,
    )


def _fake_gui(last_port):
    fake = object.__new__(led_hub.LEDHubGUI)
    fake.last_port = last_port
    return fake


def test_candidate_order_matches_old(monkeypatch):
    fake = _fake_gui("COM3")
    monkeypatch.setattr(led_hub, "FORCED_PORT", None)
    monkeypatch.setattr(
        led_hub.serial.tools.list_ports, "comports", lambda: list(PORT_CASES)
    )
    old = led_hub.LEDHubGUI._candidate_ports(fake)
    new = portlib.candidate_order([_as_port_info(p) for p in PORT_CASES], forced=None, last_port="COM3")
    assert new == old


def test_candidate_order_forced_first(monkeypatch):
    fake = _fake_gui("COM3")
    monkeypatch.setattr(led_hub, "FORCED_PORT", "COM13")
    monkeypatch.setattr(
        led_hub.serial.tools.list_ports, "comports", lambda: list(PORT_CASES)
    )
    old = led_hub.LEDHubGUI._candidate_ports(fake)
    new = portlib.candidate_order([_as_port_info(p) for p in PORT_CASES], forced="COM13", last_port="COM3")
    assert new == old
    assert new[0] == "COM13"
