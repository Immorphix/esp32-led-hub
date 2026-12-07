"""Точка входа: python -m ledhub."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .ui.qt import MainWindow
from .ui.qt.style import build_qss


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    smoke = "--smoke" in args
    args = [arg for arg in args if arg != "--smoke"]

    app = QApplication(args)
    app.setApplicationName("LED Hub")
    app.setStyleSheet(build_qss())

    window = MainWindow(start_link=not smoke)
    window.show()
    if smoke:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(1500, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
