"""Offscreen-тесты вкладки «Устройства»: таблица, скан, MAC, имена."""

from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from ledhub.app import LedHubApp
from ledhub.config import AppConfig
from ledhub.ui.qt import devices_tab as devices_module
from ledhub.ui.qt.devices_tab import DevicesTab


class FakeLink:
    def __init__(self) -> None:
        self.commands: list[str] = []
        self.forced_port = None
        self.last_port = None
        self.last_baud = None

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True

    def reconnect(self) -> None:
        pass


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def tab(qapp, monkeypatch):
    monkeypatch.setattr(devices_module, "list_ports", lambda: [])
    config = AppConfig(ble_names={"aa:bb:cc:dd:ee:01": "Тест"})
    link = FakeLink()
    app = LedHubApp(link, config)
    changes: list[bool] = []
    logs: list[str] = []
    widget = DevicesTab(app, link, lambda: changes.append(True), logs.append)
    return widget, app, link, changes, logs


def sample_status() -> dict:
    return {
        "type": "status",
        "nodes": [
            {
                "id": 1,
                "mac": "AA:AA:AA:AA:AA:01",
                "online": True,
                "strips": [
                    {"id": 1, "ble": True, "bleMac": "AA:BB:CC:DD:EE:01"},
                    {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
                ],
            },
            {
                "id": 2,
                "mac": "AA:AA:AA:AA:AA:02",
                "online": False,
                "strips": [
                    {"id": 1, "ble": False, "bleMac": "AA:BB:CC:DD:EE:02"},
                    {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
                ],
            },
        ],
    }


def test_table_from_status(tab):
    widget, app, _link, _changes, _logs = tab
    widget.update_status(sample_status())
    assert widget.device_table.rowCount() == 4
    assert [(slot.node, slot.strip) for slot in app.slots] == [(1, 1), (1, 2), (2, 1), (2, 2)]
    assert widget.device_table.item(0, 0).text() == "Тест"
    assert widget.device_table.item(0, 1).text() == "aa:bb:cc:dd:ee:01"
    assert widget.device_table.item(0, 2).text() == "ONLINE"
    assert widget.device_table.item(1, 0).text() == "свободный слот"
    assert widget.device_table.item(1, 1).text() == "—"
    assert widget.device_table.item(1, 2).text() == "OFFLINE"
    assert widget.device_table.item(2, 2).text() == "OFFLINE"
    assert widget.device_table.item(0, 4).text() == "#1"


def test_hide_offline_and_standby_marking(tab):
    widget, app, _link, _changes, _logs = tab
    status = sample_status()
    status["nodes"][1]["online"] = True
    widget.update_status(status)
    assert widget.device_table.rowCount() == 4
    assert widget.device_table.item(2, 2).text() == "STANDBY"
    assert widget.device_table.item(3, 2).text() == "STANDBY"
    assert "standby-узлов: 1" in widget.devices_status.text()

    widget.hide_offline.setChecked(True)
    assert widget.device_table.rowCount() == 1
    assert "скрыто: 3" in widget.devices_status.text()


def test_scan_dedup_and_commands(tab):
    widget, _app, link, _changes, _logs = tab
    widget.scan_ble()
    assert link.commands[-1] == "scan"
    widget.add_found("AA:BB:CC:DD:EE:01", -60, "LEDnet")
    widget.add_found("aa:bb:cc:dd:ee:01", -55, "LEDnet")
    assert widget.scan_list.count() == 1
    assert "-55" in widget.scan_list.item(0).text()

    widget.update_status(sample_status())
    widget.device_table.selectRow(1)
    widget.scan_list.setCurrentRow(0)
    widget._assign_mac()
    assert link.commands[-1] == "node 1 mac 2 aa:bb:cc:dd:ee:01"

    widget.device_table.selectRow(0)
    widget._clear_mac()
    assert link.commands[-1] == "node 1 mac clear 1"


def test_add_device_button_scans_when_empty(tab):
    widget, _app, link, _changes, logs = tab
    widget.update_status(sample_status())
    assert widget.found_combo.currentData() is None
    widget.add_device_button.click()
    assert link.commands[-1] == "scan"
    assert "BLE-скан" in logs[-1]


def test_add_device_from_active_list_auto_assigns_free_slot(tab):
    widget, app, link, _changes, logs = tab
    widget.update_status(sample_status())
    widget.scan_ble()
    widget.add_found("AA:BB:CC:DD:EE:03", -50, "LEDnet")
    assert widget.found_combo.currentData() == "aa:bb:cc:dd:ee:03"
    assert "-50" in widget.found_combo.currentText()

    widget._add_selected_found()
    assert link.commands[-1] == "node 1 mac 2 aa:bb:cc:dd:ee:03"
    assert app.slots[1].mac == "aa:bb:cc:dd:ee:03"
    assert "добавлено устройство" in logs[-1]

    # Следующее устройство автоматически пишется в следующий свободный слот.
    widget.add_found("AA:BB:CC:DD:EE:04", -60, "LEDnet")
    widget.found_combo.setCurrentIndex(
        widget.found_combo.findData("aa:bb:cc:dd:ee:04")
    )
    widget._add_selected_found()
    assert link.commands[-1] == "node 2 mac 2 aa:bb:cc:dd:ee:04"
    assert app.slots[3].mac == "aa:bb:cc:dd:ee:04"


def test_active_devices_combo_updates_and_dedups(tab):
    widget, _app, _link, _changes, _logs = tab
    widget.add_found("AA:BB:CC:DD:EE:05", -70, "LEDnet")
    widget.add_found("aa:bb:cc:dd:ee:05", -42, "LEDnet")
    assert widget.found_combo.count() == 1
    assert widget.found_combo.currentData() == "aa:bb:cc:dd:ee:05"
    assert "-42" in widget.found_combo.currentText()
    assert widget.scan_list.count() == 1


def test_add_device_duplicate_and_no_free_slots(tab):
    widget, _app, link, _changes, logs = tab
    widget.update_status(sample_status())
    widget.add_found("aa:bb:cc:dd:ee:01", -30, "Уже есть")
    widget._add_selected_found()
    assert "уже добавлено" in logs[-1]
    commands_before = list(link.commands)
    assert not any("mac" in c for c in commands_before)

    status = sample_status()
    status["nodes"][0]["strips"][1]["bleMac"] = "AA:BB:CC:DD:EE:03"
    status["nodes"][1]["strips"][1]["bleMac"] = "AA:BB:CC:DD:EE:04"
    widget.update_status(status)
    widget.scan_ble()
    widget.add_found("aa:bb:cc:dd:ee:06", -55, "Новая")
    link.commands.clear()
    widget._add_selected_found()
    assert link.commands == []
    assert "Нет свободных слотов" in logs[-1]


def test_save_device_name(tab):
    widget, app, _link, changes, _logs = tab
    widget.update_status(sample_status())
    widget.device_table.selectRow(0)
    widget.device_name.setText("  Новое имя  ")
    widget._save_device_name()
    assert app.config.ble_names["aa:bb:cc:dd:ee:01"] == "Новое имя"
    assert changes
    assert widget.device_table.item(0, 0).text() == "Новое имя"


def test_manage_selected_sets_target(tab):
    widget, app, _link, changes, _logs = tab
    widget.update_status(sample_status())
    widget.device_table.selectRow(0)
    widget._manage_selected()
    assert app.config.target == 1
    assert app.config.target_mac == "aa:bb:cc:dd:ee:01"
    assert changes


def test_refresh_devices_sends_json(tab):
    widget, _app, link, _changes, _logs = tab
    widget.refresh_devices()
    assert link.commands[-1] == "status json"


def test_main_window_parses_status_json(qapp, tmp_path):
    from ledhub.ui.qt.main_window import MainWindow

    window = MainWindow(config_path=tmp_path / "cfg.json", start_link=False)
    window._handle_status_json(json.dumps(sample_status()))
    assert window.devices.device_table.rowCount() == 4
    assert [(slot.node, slot.strip) for slot in window.app.slots] == [
        (1, 1),
        (1, 2),
        (2, 1),
        (2, 2),
    ]
    assert window.control.target_combo.count() == 5
    window.close()


def test_table_from_status_four_strips(tab):
    widget, _app, _link, _changes, _logs = tab
    status = sample_status()
    status["nodes"][0]["strips"] = [
        {"id": 1, "ble": True, "bleMac": "AA:BB:CC:DD:EE:01"},
        {"id": 2, "ble": False, "bleMac": "00:00:00:00:00:00"},
        {"id": 3, "ble": False, "bleMac": "00:00:00:00:00:00"},
        {"id": 4, "ble": False, "bleMac": "00:00:00:00:00:00"},
    ]
    widget.update_status(status)
    assert widget.device_table.rowCount() == 6
    assert widget.device_table.item(3, 4).text() == "#4"