"""Точка входа: python -m ledhub."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QLockFile, QStandardPaths
from PySide6.QtWidgets import QApplication, QMessageBox

from . import config
from .ui.qt import MainWindow
from .ui.qt.style import build_qss

LOCK_NAME = "ledhub-app.lock"


def acquire_instance_lock(
    path: str | os.PathLike[str] | None = None,
) -> QLockFile | None:
    """Один экземпляр: второй процесс не должен дёргать тот же COM-порт."""
    if path is None:
        base = QStandardPaths.writableLocation(QStandardPaths.TempLocation)
        path = os.path.join(base, LOCK_NAME)
    lock = QLockFile(str(path))
    lock.setStaleLockTime(30_000)
    if lock.tryLock(100):
        return lock
    return None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    smoke = "--smoke" in args
    args = [arg for arg in args if arg != "--smoke"]

    app = QApplication(args)
    app.setApplicationName("LED Hub")
    app.setStyleSheet(build_qss())

    lock = None
    if not smoke:
        lock = acquire_instance_lock()
        if lock is None:
            QMessageBox.information(
                None,
                "LED Hub",
                "LED Hub уже открыт.\n"
                "Переключитесь на уже запущенное окно "
                "(возможно, оно свёрнуто в системный трей).",
            )
            return 0

    window = MainWindow(config_path=config.default_config_path(), start_link=not smoke)
    window.show()
    if smoke:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(1500, app.quit)
    result = app.exec()
    if lock is not None:
        lock.unlock()
    return result


if __name__ == "__main__":
    raise SystemExit(main())
