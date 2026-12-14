"""Offscreen-тесты системного трея."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from ledhub.ui.qt.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_tray_icon_renders_and_is_skipped_offscreen(qapp, tmp_path):
    window = MainWindow(config_path=tmp_path / "cfg.json", start_link=False)
    assert not window._tray_icon().isNull()
    if QApplication.platformName() == "offscreen":
        assert window.tray is None
    window._force_quit = True
    window.close()
