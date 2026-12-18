"""Тесты serial-слоя: порядок скоростей, probe, адаптер портов."""

from types import SimpleNamespace

import pytest

from ledhub.hardware import link


class FakeSerial:
    def __init__(self, reply: bytes = b"", on_write=None):
        self.reply = reply
        self.written: list[bytes] = []
        self.on_write = on_write
        self._buf = b""
        self.closed = False

    def reset_input_buffer(self):
        self._buf = b""

    def write(self, data: bytes):
        self.written.append(data)
        if self.on_write:
            self.on_write(self, data)
        return len(data)

    def flush(self):
        pass

    @property
    def in_waiting(self):
        return len(self._buf)

    def read(self, _size: int = 1):
        chunk, self._buf = self._buf, b""
        return chunk

    def close(self):
        self.closed = True


def test_baud_order_puts_last_first():
    order = link.baud_order(921600)
    assert order[0] == 921600
    assert len(order) == len(link.BAUD_CANDIDATES)
    assert set(order) == set(link.BAUD_CANDIDATES)


def test_baud_order_ignores_unknown():
    assert link.baud_order(12345) == list(link.BAUD_CANDIDATES)
    assert link.baud_order(None) == list(link.BAUD_CANDIDATES)


def test_probe_detects_status_reply():
    def reply(ser, data):
        if data == b"status\n":
            ser._buf = b"[STATUS] ok\r\n"

    ser = FakeSerial(on_write=reply)
    assert link.probe_board(ser, timeout=0.5, ping_interval=0.01) is True
    assert b"status\n" in ser.written


def test_probe_detects_ready_reply():
    def reply(ser, data):
        ser._buf = b"[READY] boot\r\n"

    ser = FakeSerial(on_write=reply)
    assert link.probe_board(ser, timeout=0.5, ping_interval=0.01) is True


def test_probe_times_out_on_silence():
    ser = FakeSerial()
    assert link.probe_board(ser, timeout=0.15, ping_interval=0.05) is False
    assert ser.written


def test_probe_handles_write_error():
    def boom(_ser, _data):
        raise OSError("port is gone")

    ser = FakeSerial(on_write=boom)
    assert link.probe_board(ser, timeout=0.3, ping_interval=0.01) is False


def test_looks_busy_detects_permission_error():
    exc = link.serial.SerialException(
        "could not open port 'COM3': PermissionError(13, 'Отказано в доступе.')"
    )
    assert link.looks_busy(exc) is True


def test_looks_busy_ignores_other_errors():
    assert link.looks_busy(link.serial.SerialException("could not open port 'COM8'")) is False


def test_detect_reports_busy_port(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise link.serial.SerialException(
            "could not open port 'COM3': PermissionError(13, 'Отказано в доступе.')"
        )

    states = []
    serial_link = link.SerialLink(lambda _event: None, states.append, forced_port="COM3")
    monkeypatch.setattr(link, "list_ports", lambda: [])
    monkeypatch.setattr(link.portlib, "candidate_order", lambda *_a, **_k: ["COM3"])
    monkeypatch.setattr(link.serial, "Serial", refuse)
    serial_link._running.set()

    assert serial_link._detect() is False
    assert states
    assert "занят" in states[0].message


def test_detect_reports_silent_board(monkeypatch):
    class Silent:
        closed = False

        def reset_input_buffer(self):
            pass

        def write(self, data: bytes):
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

    states = []
    serial_link = link.SerialLink(lambda _event: None, states.append, forced_port="COM3")
    monkeypatch.setattr(link, "list_ports", lambda: [])
    monkeypatch.setattr(link.portlib, "candidate_order", lambda *_a, **_k: ["COM3"])
    monkeypatch.setattr(link.serial, "Serial", lambda *_a, **_k: Silent())
    monkeypatch.setattr(link, "baud_order", lambda _last: [921600])
    monkeypatch.setattr(link, "prepare_port", lambda _ser: None)
    monkeypatch.setattr(link, "probe_board", lambda _ser: False)
    monkeypatch.setattr(link.time, "sleep", lambda _seconds: None)
    serial_link._running.set()

    assert serial_link._detect() is False
    assert states
    assert "не ответила" in states[0].message


def test_list_ports_maps_pyserial(monkeypatch):
    fake = SimpleNamespace(
        device="COM3",
        description="USB-Enhanced-SERIAL CH343",
        manufacturer="wch.cn",
        product="",
        vid=0x1A86,
        pid=0x55D3,
    )
    monkeypatch.setattr(link.serial_list_ports, "comports", lambda: [fake])
    result = link.list_ports()
    assert result[0].device == "COM3"
    assert result[0].vid == 0x1A86
    assert result[0].manufacturer == "wch.cn"


def test_worker_sleeps_when_serial_buffer_empty(monkeypatch):
    sleeps: list[float] = []
    serial_link = link.SerialLink(lambda _event: None, lambda _state: None, forced_port="COM3")
    serial_link._connected = True
    serial_link._serial = SimpleNamespace(in_waiting=0)
    serial_link._running.set()
    serial_link._last_status_sent = 0.0

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        serial_link._running.clear()

    monkeypatch.setattr(link.time, "sleep", fake_sleep)
    monkeypatch.setattr(link.time, "monotonic", lambda: 0.0)

    serial_link._worker()

    assert sleeps == [0.005]
