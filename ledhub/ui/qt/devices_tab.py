"""Вкладка «Устройства»: порт, скорость, названия лент, сервисные команды."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...hardware.link import list_ports

BAUDS = (2000000, 1500000, 921600, 460800, 230400, 115200, 57600)


class DevicesTab(QWidget):
    names_changed = Signal()

    def __init__(self, app, link, on_change, log, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self.link = link
        self.on_change = on_change
        self.log = log
        self._build()
        self.refresh_ports()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        layout.addWidget(self._build_port())
        layout.addWidget(self._build_names())

        service = QGroupBox("Сервисные команды")
        grid = QHBoxLayout(service)
        for title, command in (
            ("Сканировать BLE", "scan"),
            ("Показать MAC", "mac show"),
            ("Узлы шлюза", "nodes"),
            ("Статус JSON", "status json"),
            ("Инфо", "info"),
        ):
            button = QPushButton(title)
            button.clicked.connect(lambda _checked=False, cmd=command: self._send(cmd))
            grid.addWidget(button)
        grid.addStretch(1)
        layout.addWidget(service)

        hint = QLabel(
            "Числовой префикс адресует узел и обе его ленты. "
            "Конкретная лента — команда node <id> <strip> …"
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)

    def _build_port(self) -> QGroupBox:
        box = QGroupBox("Порт")
        grid = QHBoxLayout(box)
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(240)
        grid.addWidget(self.port_combo, 1)

        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(self.refresh_ports)
        grid.addWidget(self.refresh_button)

        self.baud_combo = QComboBox()
        for baud in BAUDS:
            self.baud_combo.addItem(str(baud), baud)
        grid.addWidget(self.baud_combo)

        self.connect_button = QPushButton("Подключиться")
        self.connect_button.clicked.connect(self._connect)
        grid.addWidget(self.connect_button)
        return box

    def _build_names(self) -> QGroupBox:
        box = QGroupBox("Названия лент")
        grid = QHBoxLayout(box)
        self.name_edits: list[QLineEdit] = []
        for index, name in enumerate(self.app.config.strip_names[:2], start=1):
            grid.addWidget(QLabel(f"Лента {index}:"))
            edit = QLineEdit(name)
            edit.setMaxLength(24)
            self.name_edits.append(edit)
            grid.addWidget(edit, 1)
        save = QPushButton("Сохранить названия")
        save.clicked.connect(self._save_names)
        grid.addWidget(save)
        return box

    # ---------- действия ----------

    def refresh_ports(self) -> None:
        current = (
            self.port_combo.currentData()
            or self.link.forced_port
            or self.link.last_port
            or self.app.config.port
        )
        self.port_combo.clear()
        for info in list_ports():
            label = info.device
            if info.description:
                label += f" — {info.description}"
            self.port_combo.addItem(label, info.device)
        index = self.port_combo.findData(current) if current else -1
        if index >= 0:
            self.port_combo.setCurrentIndex(index)

        baud = self.app.config.baud or 921600
        index = self.baud_combo.findData(baud)
        if index >= 0:
            self.baud_combo.setCurrentIndex(index)

    def _connect(self) -> None:
        port = self.port_combo.currentData()
        baud = self.baud_combo.currentData()
        if not port:
            self.log("Порт не выбран")
            return
        self.link.forced_port = port
        self.link.last_port = port
        self.link.last_baud = baud
        self.app.config = replace(self.app.config, port=port, baud=baud)
        self.on_change()
        self.log(f"Подключение: {port} @ {baud}")
        self.link.reconnect()

    def _save_names(self) -> None:
        names = [" ".join(edit.text().split()) for edit in self.name_edits]
        if not all(names) or len({name.casefold() for name in names}) != len(names):
            self.log("Названия должны быть непустыми и уникальными")
            return
        self.app.config = replace(self.app.config, strip_names=names)
        self.on_change()
        self.names_changed.emit()
        self.log(f"Названия сохранены: {names[0]}, {names[1]}")

    def _send(self, command: str) -> None:
        if not self.link.send(command):
            self.log(f"Нет связи, команда не отправлена: {command}")
