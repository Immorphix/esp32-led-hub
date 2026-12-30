"""Тесты tools/set_wifi.py: пробелы в SSID/пароле не должны теряться."""

from __future__ import annotations

import sys

import pytest

from tools import set_wifi as sw


class FakeSerial:
    def __init__(self) -> None:
        self.in_waiting = 0
        self.dtr = True
        self.rts = True
        self.closed = False

    def read(self, _size: int = 1) -> bytes:
        return b""

    def close(self) -> None:
        self.closed = True


@pytest.fixture()
def wifi_env(monkeypatch):
    sent: list[str] = []
    serial = FakeSerial()

    def fake_open_board(port: str):
        assert port == "COM1"
        return serial, 115200

    def fake_send_command(_ser, command: str, _markers, timeout: float = 2.0) -> str:
        sent.append(command)
        if command.startswith("wifi ssid "):
            return "[WIFI] ssid saved\n"
        if command.startswith("wifi pass "):
            return "[WIFI] pass saved\n[WIFI] connected ssid=x ip=192.168.1.10 ch=6 rssi=-40\n"
        raise AssertionError(f"неожиданная команда: {command!r}")

    monkeypatch.setattr(sw, "open_board", fake_open_board)
    monkeypatch.setattr(sw, "send_command", fake_send_command)
    monkeypatch.setattr(sys, "argv", ["set_wifi.py", "--port", "COM1"])
    return sent, serial


def test_spaces_in_ssid_and_password_are_preserved(monkeypatch, wifi_env):
    sent, serial = wifi_env
    monkeypatch.setattr("builtins.input", lambda _prompt="": "  My Net  ")
    monkeypatch.setattr(sw.getpass, "getpass", lambda _prompt="": " pass word ")

    assert sw.main() == 0
    assert sent == ["wifi ssid   My Net  ", "wifi pass  pass word "]
    assert serial.closed is True


def test_ssid_argument_spaces_are_preserved(monkeypatch, wifi_env):
    sent, _serial = wifi_env
    monkeypatch.setattr(
        sys, "argv", ["set_wifi.py", "--port", "COM1", "--ssid", "My Net "]
    )
    monkeypatch.setattr(sw.getpass, "getpass", lambda _prompt="": "secret ")

    assert sw.main() == 0
    assert sent == ["wifi ssid My Net ", "wifi pass secret "]


def test_empty_ssid_sends_nothing(monkeypatch, wifi_env):
    sent, serial = wifi_env
    monkeypatch.setattr("builtins.input", lambda _prompt="": "")
    monkeypatch.setattr(sw.getpass, "getpass", lambda _prompt="": "secret")

    assert sw.main() == 1
    assert sent == []
    assert serial.closed is True


def test_spaces_only_ssid_is_rejected(monkeypatch, wifi_env):
    sent, serial = wifi_env
    monkeypatch.setattr("builtins.input", lambda _prompt="": "   ")
    monkeypatch.setattr(sw.getpass, "getpass", lambda _prompt="": "secret")

    assert sw.main() == 1
    assert sent == []
    assert serial.closed is True
