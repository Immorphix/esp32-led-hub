"""Один экземпляр приложения: второй процесс не должен открывать тот же порт."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_second_instance_is_rejected(qapp, tmp_path):
    from ledhub.__main__ import acquire_instance_lock

    lock_path = tmp_path / "ledhub-test.lock"
    first = acquire_instance_lock(lock_path)
    assert first is not None
    try:
        assert acquire_instance_lock(lock_path) is None
    finally:
        first.unlock()

    again = acquire_instance_lock(lock_path)
    assert again is not None
    again.unlock()
