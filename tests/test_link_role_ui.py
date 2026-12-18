"""Тесты ролей платы (шлюз/узел), выбора порта в UI и подсказок.

Без реальных COM-портов и сети: serial, list_ports, probe/detect и время
подменяются фейками.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from ledhub.hardware import link
from ledhub.hardware import ports as portlib

ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------
# 1) detect_gateway
# --------------------------------------------------------------------------


class FakeSerial:
    """Отвечает на запись заданным буфером; умеет падать на write/read."""

    def __init__(self, reply: bytes = b"", *, write_error: bool = False, read_error: bool = False):
        self.reply = reply
        self.write_error = write_error
        self.read_error = read_error
        self.written: list[bytes] = []
        self._buf = b""
        self.closed = False

    def reset_input_buffer(self):
        self._buf = b""

    def write(self, data: bytes):
        if self.write_error:
            raise OSError("port is gone")
        self.written.append(data)
        if self.reply:
            self._buf = self.reply
        return len(data)

    def flush(self):
        pass

    @property
    def in_waiting(self):
        return len(self._buf)

    def read(self, _size: int = 1):
        if self.read_error:
            raise OSError("read failed")
        chunk, self._buf = self._buf, b""
        return chunk

    def close(self):
        self.closed = True


def test_detect_gateway_true_on_nodes_reply():
    ser = FakeSerial(b"[NODES] count=1\r\n")
    assert link.detect_gateway(ser, timeout=0.15, interval=0.02) is True
    assert b"nodes\n" in ser.written


def test_detect_gateway_false_on_silence():
    ser = FakeSerial()
    assert link.detect_gateway(ser, timeout=0.15, interval=0.02) is False
    assert ser.written  # команду всё-таки отправляли


def test_detect_gateway_false_on_write_error():
    ser = FakeSerial(b"[NODES] count=1\r\n", write_error=True)
    assert link.detect_gateway(ser, timeout=0.15, interval=0.02) is False


def test_detect_gateway_false_on_read_error():
    ser = FakeSerial(b"[NODES] count=1\r\n", read_error=True)
    assert link.detect_gateway(ser, timeout=0.15, interval=0.02) is False


# --------------------------------------------------------------------------
# 2-5) SerialLink._detect: шлюз важнее узла, узел как fallback, нет плат
# --------------------------------------------------------------------------


class BoardPort:
    """Фейковый открытый порт с ролью: отвечает ли и шлюз ли это."""

    def __init__(self, device: str, baud: int, *, respond: bool):
        self.device = device
        self.baud = baud
        self.respond = respond
        self.written: list[bytes] = []
        self.closed = False

    def reset_input_buffer(self):
        pass

    def write(self, data: bytes):
        self.written.append(data)
        return len(data)

    def flush(self):
        pass

    @property
    def in_waiting(self):
        return 0

    def read(self, _size: int = 1):
        return b""

    def close(self):
        self.closed = True


def _setup_detect(monkeypatch, order, *, respond, gateway=()):
    """Готовит SerialLink с фейковыми портами. respond/gateway — множества устройств."""
    created: dict[str, BoardPort] = {}
    states: list[link.LinkState] = []

    def factory(device, baud, **_kwargs):
        port = BoardPort(device, baud, respond=device in respond)
        created[device] = port
        return port

    monkeypatch.setattr(link, "list_ports", lambda: [portlib.PortInfo(device=d) for d in order])
    monkeypatch.setattr(link.portlib, "candidate_order", lambda *_a, **_k: list(order))
    monkeypatch.setattr(link.serial, "Serial", factory)
    monkeypatch.setattr(link, "prepare_port", lambda _ser: None)
    monkeypatch.setattr(link, "probe_board", lambda ser: ser.respond)
    monkeypatch.setattr(link, "detect_gateway", lambda ser: ser.device in gateway)
    monkeypatch.setattr(link.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(link.SerialLink, "_maybe_raise_baudrate", lambda _self: None)

    serial_link = link.SerialLink(lambda _event: None, states.append)
    serial_link._running.set()
    return serial_link, states, created


def _written_text(port: BoardPort) -> list[str]:
    return [chunk.decode("utf-8", "replace") for chunk in port.written]


def test_detect_prefers_gateway_over_node(monkeypatch):
    serial_link, states, created = _setup_detect(
        monkeypatch, ["COM7", "COM5"], respond={"COM7", "COM5"}, gateway={"COM5"}
    )

    assert serial_link._detect() is True
    assert serial_link.last_port == "COM5"
    assert serial_link._serial is created["COM5"]
    assert created["COM7"].closed is True
    assert created["COM5"].closed is False
    assert "status\n" in _written_text(created["COM5"])
    assert [(state.connected, state.port) for state in states if state.connected][-1] == (
        True,
        "COM5",
    )


def test_detect_falls_back_to_node_when_no_gateway(monkeypatch):
    serial_link, _states, created = _setup_detect(
        monkeypatch, ["COM7", "COM5"], respond={"COM7", "COM5"}
    )

    assert serial_link._detect() is True
    assert serial_link.last_port == "COM7"
    assert serial_link._serial is created["COM7"]
    assert created["COM7"].closed is False
    assert created["COM5"].closed is True
    assert "status\n" in _written_text(created["COM7"])


def test_detect_single_node_port(monkeypatch):
    serial_link, _states, created = _setup_detect(monkeypatch, ["COM3"], respond={"COM3"})

    assert serial_link._detect() is True
    assert serial_link.last_port == "COM3"
    assert serial_link._serial is created["COM3"]
    assert created["COM3"].closed is False


def test_detect_gateway_first_does_not_open_second_port(monkeypatch):
    serial_link, _states, created = _setup_detect(
        monkeypatch, ["COM5", "COM7"], respond={"COM5", "COM7"}, gateway={"COM5"}
    )

    assert serial_link._detect() is True
    assert serial_link.last_port == "COM5"
    assert list(created) == ["COM5"]
    assert created["COM5"].closed is False


def test_detect_reports_no_board(monkeypatch):
    serial_link, states, _created = _setup_detect(monkeypatch, ["COM7", "COM5"], respond=set())

    assert serial_link._detect() is False
    final = states[-1].message
    assert "Плата ESP32 не найдена" in final
    assert "USB-кабель" in final
    assert "CH343" in final
    assert states[-1].connected is False


# --------------------------------------------------------------------------
# 6) DevicesTab: список портов, Auto/конкретный порт, подсказка
# --------------------------------------------------------------------------


pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from ledhub.app import LedHubApp  # noqa: E402
from ledhub.config import AppConfig  # noqa: E402
from ledhub.ui.qt import devices_tab as devices_module  # noqa: E402
from ledhub.ui.qt.devices_tab import DevicesTab  # noqa: E402


class FakeLink:
    def __init__(self) -> None:
        self.commands: list[str] = []
        self.forced_port = None
        self.last_port = None
        self.last_baud = None
        self.reconnects = 0

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True

    def reconnect(self) -> None:
        self.reconnects += 1


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def tab(qapp, monkeypatch):
    monkeypatch.setattr(
        devices_module,
        "list_ports",
        lambda: [
            portlib.PortInfo(device="COM9", description="USB-SERIAL CH343"),
            SimpleNamespace(device="COM10", description="USB JTAG/serial debug unit"),
        ],
    )
    config = AppConfig()
    fake_link = FakeLink()
    app = LedHubApp(fake_link, config)
    changes: list[bool] = []
    logs: list[str] = []
    widget = DevicesTab(app, fake_link, lambda: changes.append(True), logs.append)
    return widget, app, fake_link, changes, logs


def test_ports_combo_lists_auto_first(tab):
    widget, _app, _link, _changes, _logs = tab
    assert widget.port_combo.itemText(0) == "Авто (рекомендуется)"
    assert widget.port_combo.itemData(0) == ""
    assert widget.port_combo.itemData(1) == "COM9"
    assert "COM9" in widget.port_combo.itemText(1)
    assert widget.port_combo.itemData(2) == "COM10"
    assert widget.port_combo.count() == 3
    assert widget.baud_combo.isVisible() is False


def test_legacy_name_edits_not_built(tab):
    widget, _app, _link, _changes, _logs = tab
    assert hasattr(widget, "name_edits") is False


def test_hint_mentions_four_strips(tab):
    widget, _app, _link, _changes, _logs = tab
    texts = [label.text() for label in widget.findChildren(QLabel)]
    hint = next(text for text in texts if "MAC ленты" in text)
    assert "<1..4>" in hint
    assert "<1|2>" not in hint
    assert all("<1|2>" not in text for text in texts)


def test_connect_auto_clears_forced_port(tab):
    widget, app, fake_link, changes, logs = tab
    widget.port_combo.setCurrentIndex(0)

    widget._connect()

    assert fake_link.forced_port is None
    assert fake_link.last_port is None
    assert fake_link.last_baud is None
    assert app.config.port is None
    assert app.config.baud is None
    assert fake_link.reconnects == 1
    assert changes
    assert any("автоопределение" in line for line in logs)


def test_connect_specific_port(tab):
    widget, app, fake_link, changes, logs = tab
    index = widget.port_combo.findData("COM9")
    assert index > 0
    widget.port_combo.setCurrentIndex(index)

    widget._connect()

    assert fake_link.forced_port == "COM9"
    assert fake_link.last_port == "COM9"
    assert fake_link.last_baud is None
    assert app.config.port == "COM9"
    assert app.config.baud is None
    assert fake_link.reconnects == 1
    assert changes
    assert any("COM9" in line for line in logs)


# --------------------------------------------------------------------------
# 7) ControlTab.set_link_state
# --------------------------------------------------------------------------


@pytest.fixture
def control_tab(qapp):
    from ledhub.ui.qt.control_tab import ControlTab

    app = LedHubApp(FakeLink(), AppConfig())
    return ControlTab(app, FakeLink(), lambda: None, lambda _message: None)


def test_control_tab_connected_label(control_tab):
    from ledhub.ui import theme

    control_tab.set_link_state(link.LinkState(True, "COM5", 921600, "Порт: COM5 @ 921600 бод"))
    text = control_tab.port_label.text()
    assert "COM5" in text
    assert "подключено" in text
    assert "921600" in text
    assert "@" not in text
    assert "бод" not in text
    assert control_tab.port_label.wordWrap() is True
    assert theme.OK in control_tab.port_label.styleSheet()


def test_control_tab_disconnected_shows_message(control_tab):
    from ledhub.ui import theme

    message = (
        "Плата ESP32 не найдена. Проверьте USB-кабель (нужен с передачей данных), "
        "установите драйвер CH343 и закройте программы, использующие COM-порт."
    )
    control_tab.set_link_state(link.LinkState(False, message=message))
    text = control_tab.port_label.text()
    assert "CH343" in text
    assert "USB-кабель" in text
    assert theme.MUTED in control_tab.port_label.styleSheet()


# --------------------------------------------------------------------------
# 8) tools/provision.py: хватает одного online-узла
# --------------------------------------------------------------------------


def _load_provision():
    path = ROOT / "tools" / "provision.py"
    spec = importlib.util.spec_from_file_location("provision_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_provision_source_accepts_single_node():
    source = (ROOT / "tools" / "provision.py").read_text(encoding="utf-8")
    assert "online >= 2" not in source
    assert "online >= 1" in source


def test_provision_check_gateway_true_with_one_online_node(monkeypatch):
    provision = _load_provision()

    class FakeBoard:
        def __init__(self):
            self.written: list[bytes] = []
            self.closed = False

        def reset_input_buffer(self):
            pass

        def write(self, data: bytes):
            self.written.append(data)
            return len(data)

        def flush(self):
            pass

        @property
        def in_waiting(self):
            return 0

        def read(self, _size: int = 1):
            return b""

        def close(self):
            self.closed = True

    board = FakeBoard()
    monkeypatch.setattr(provision, "open_board", lambda _port: (board, 921600))
    monkeypatch.setattr(provision.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(provision, "send_command", lambda *_a, **_k: "[STATUS] nodes=1\r\n")
    monkeypatch.setattr(
        provision,
        "read_until",
        lambda *_a, **_k: "[NODES] count=1\r\n#1 node=1 ONLINE\r\n",
    )
    monkeypatch.setattr(provision, "read_for", lambda *_a, **_k: "")

    assert provision.check_gateway("COM5") is True
    assert board.closed is True
