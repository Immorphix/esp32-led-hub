"""Вкладка «Устройства»: порт, узлы/ленты, BLE-скан, имена, сервис."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...hardware.link import list_ports

BAUDS = (2000000, 1500000, 921600, 460800, 230400, 115200, 57600)


class DevicesTab(QWidget):
    names_changed = Signal()
    target_changed = Signal()

    def __init__(self, app, link, on_change, log, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self.link = link
        self.on_change = on_change
        self.log = log
        self._found: dict[str, tuple[int, str]] = {}
        self._build()
        self.refresh_ports()

    # ---------- построение ----------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.addWidget(self._build_port())
        layout.addWidget(self._build_devices())
        layout.addWidget(self._build_scan())
        layout.addWidget(self._build_service())

        hint = QLabel(
            "«Добавить устройство»: выберите найденную ленту в списке «Активные устройства» — "
            "MAC ленты автоматически запишется в первый свободный слот. Вручную — "
            "node <id> mac <1..4> <mac>, очистка — node <id> mac clear <1..4>. "
            "«Сканировать BLE» ищет свободные ленты; уже подключённые могут не находиться."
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
        self.port_combo.setToolTip("Обычно порт и скорость находятся автоматически. Конкретный COM-порт выбирайте только при нескольких платах или для ручного подключения.")
        grid.addWidget(self.port_combo, 1)

        self.refresh_button = QPushButton("Обновить")
        self.refresh_button.clicked.connect(self.refresh_ports)
        grid.addWidget(self.refresh_button)

        self.baud_combo = QComboBox()
        for baud in BAUDS:
            self.baud_combo.addItem(str(baud), baud)
        self.baud_combo.setVisible(False)
        grid.addWidget(self.baud_combo)

        self.connect_button = QPushButton("Подключиться")
        self.connect_button.clicked.connect(self._connect)
        grid.addWidget(self.connect_button)
        return box

    def _build_devices(self) -> QGroupBox:
        box = QGroupBox("Узлы и ленты")
        layout = QVBoxLayout(box)

        row = QHBoxLayout()
        refresh = QPushButton("Обновить устройства")
        refresh.clicked.connect(self.refresh_devices)
        row.addWidget(refresh)
        self.manage_button = QPushButton("Управлять")
        self.manage_button.clicked.connect(self._manage_selected)
        row.addWidget(self.manage_button)
        self.devices_status = QLabel("Нет данных")
        self.devices_status.setObjectName("muted")
        row.addWidget(self.devices_status, 1)
        layout.addLayout(row)

        self.hide_offline = QCheckBox("Скрыть offline/standby")
        self.hide_offline.setChecked(False)
        self.hide_offline.toggled.connect(self._on_hide_offline_toggled)
        layout.addWidget(self.hide_offline)

        self.device_table = QTableWidget(0, 6)
        self.device_table.setHorizontalHeaderLabels(
            ["Лента", "MAC ленты", "Состояние", "Узел", "Слот", "MAC узла"]
        )
        self.device_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.device_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.device_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.device_table.verticalHeader().setVisible(False)
        self.device_table.horizontalHeader().setStretchLastSection(True)
        self.device_table.setMinimumHeight(150)
        self.device_table.itemSelectionChanged.connect(self._on_device_selected)
        layout.addWidget(self.device_table)
        return box

    def _build_scan(self) -> QGroupBox:
        box = QGroupBox("Поиск BLE-лент")
        layout = QVBoxLayout(box)

        row = QHBoxLayout()
        scan = QPushButton("Сканировать BLE")
        scan.clicked.connect(self.scan_ble)
        row.addWidget(scan)
        self.scan_status = QLabel("Нажмите «Сканировать BLE»")
        self.scan_status.setObjectName("muted")
        row.addWidget(self.scan_status, 1)
        layout.addLayout(row)

        self.scan_list = QListWidget()
        self.scan_list.setMaximumHeight(130)
        self.scan_list.itemSelectionChanged.connect(self._update_assign_state)
        layout.addWidget(self.scan_list)

        add_row = QHBoxLayout()
        add_row.addWidget(QLabel("Активные устройства:"))
        self.found_combo = QComboBox()
        self.found_combo.setMinimumWidth(260)
        self.found_combo.setToolTip("Найденные BLE-ленты; выбор автоматически запишет MAC в первый свободный слот.")
        self.found_combo.activated.connect(self._add_selected_found)
        add_row.addWidget(self.found_combo, 1)
        self.add_device_button = QPushButton("Добавить устройство")
        self.add_device_button.clicked.connect(self._on_add_device_clicked)
        add_row.addWidget(self.add_device_button)
        layout.addLayout(add_row)
        self._sync_found_combo()

        row2 = QHBoxLayout()
        self.assign_button = QPushButton("Привязать MAC к выбранной ленте")
        self.assign_button.clicked.connect(self._assign_mac)
        row2.addWidget(self.assign_button)
        self.clear_button = QPushButton("Очистить MAC")
        self.clear_button.clicked.connect(self._clear_mac)
        row2.addWidget(self.clear_button)
        row2.addStretch(1)
        layout.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Имя ленты:"))
        self.device_name = QLineEdit()
        self.device_name.setMaxLength(32)
        row3.addWidget(self.device_name, 1)
        self.save_name_button = QPushButton("Сохранить имя")
        self.save_name_button.clicked.connect(self._save_device_name)
        row3.addWidget(self.save_name_button)
        layout.addLayout(row3)

        self._update_assign_state()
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

    def _build_service(self) -> QGroupBox:
        box = QGroupBox("Сервисные команды")
        row = QHBoxLayout(box)
        for title, command in (
            ("MAC на шлюзе", "mac show"),
            ("Узлы шлюза", "nodes"),
            ("Статус JSON", "status json"),
            ("Инфо", "info"),
        ):
            button = QPushButton(title)
            button.clicked.connect(lambda _checked=False, cmd=command: self._send(cmd))
            row.addWidget(button)
        row.addStretch(1)
        return box

    # ---------- порт ----------

    def refresh_ports(self) -> None:
        current = self.port_combo.currentData()
        if current == "":
            selected = ""
        elif current:
            selected = current
        else:
            selected = self.link.forced_port or ""
        self.port_combo.clear()
        self.port_combo.addItem("Авто (рекомендуется)", "")
        for info in list_ports():
            label = info.device
            if info.description:
                label += f" — {info.description}"
            self.port_combo.addItem(label, info.device)
        if selected:
            index = self.port_combo.findData(selected)
            self.port_combo.setCurrentIndex(index if index >= 0 else 0)
        else:
            self.port_combo.setCurrentIndex(0)
        baud = self.app.config.baud or 921600
        index = self.baud_combo.findData(baud)
        if index >= 0:
            self.baud_combo.setCurrentIndex(index)

    def _connect(self) -> None:
        port = self.port_combo.currentData() or None
        if port:
            self.link.forced_port = port
            self.link.last_port = port
            self.log(f"Подключение: {port} (скорость подберётся автоматически)")
        else:
            self.link.forced_port = None
            self.link.last_port = None
            self.log("Подключение: автоопределение порта и скорости")
        self.link.last_baud = None
        self.app.config = replace(self.app.config, port=port, baud=None)
        self.on_change()
        self.link.reconnect()

    # ---------- устройства и BLE ----------

    def refresh_devices(self) -> None:
        if self.link.send("status json"):
            self.devices_status.setText("Запрос статуса…")
        else:
            self.devices_status.setText("Нет связи")

    def scan_ble(self) -> None:
        self._found.clear()
        self.scan_list.clear()
        self._sync_found_combo()
        self.scan_status.setText("Сканирую BLE (3 с)…")
        if not self.link.send("scan"):
            self.scan_status.setText("Нет связи")

    def add_found(self, mac: str, rssi: int = 0, name: str = "") -> None:
        mac = mac.strip().lower()
        if not mac:
            return
        self._found[mac] = (int(rssi), name)
        text = self._found_text(mac)
        for row in range(self.scan_list.count()):
            item = self.scan_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == mac:
                item.setText(text)
                break
        else:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, mac)
            self.scan_list.addItem(item)
        self.scan_status.setText(f"Найдено лент: {len(self._found)}")
        self._sync_found_combo()

    def _sync_found_combo(self, select_mac: str | None = None) -> None:
        if not hasattr(self, "found_combo"):
            return
        current = select_mac if select_mac is not None else self.found_combo.currentData()
        self.found_combo.blockSignals(True)
        self.found_combo.clear()
        for mac in self._found:
            self.found_combo.addItem(self._found_text(mac), mac)
        if self.found_combo.count() == 0:
            self.found_combo.addItem("Нет найденных устройств — нажмите «Сканировать BLE»", None)
        else:
            index = self.found_combo.findData(current)
            self.found_combo.setCurrentIndex(index if index >= 0 else 0)
        self.found_combo.blockSignals(False)

    def _found_text(self, mac: str) -> str:
        rssi, name = self._found[mac]
        parts = [mac, f"{rssi} dBm"]
        if name:
            parts.append(name)
        return "  ".join(parts)

    def _on_add_device_clicked(self) -> None:
        if not self._found:
            self.scan_ble()
            self.scan_status.setText("Сканирую BLE (3 с)… выберите устройство в списке")
            self.log("BLE-скан запущен: выберите найденное устройство в списке «Активные устройства»")
            return
        self.found_combo.showPopup()

    def _add_selected_found(self, _index: int = -1) -> None:
        mac = self.found_combo.currentData()
        if not mac:
            self.log("Сначала найдите устройство кнопкой «Сканировать BLE»")
            return
        self._add_device_mac(str(mac))

    def _add_device_mac(self, mac: str) -> None:
        mac = mac.strip().lower()
        if not mac:
            return
        if not self.app.slots:
            self.log("Нет данных о слотах — нажмите «Обновить устройства»")
            self.refresh_devices()
            return
        for slot in self.app.slots:
            if slot.mac == mac:
                self.log(f"Устройство уже добавлено: узел {slot.node}, лента {slot.strip}")
                return
        free_index = next(
            (index for index, slot in enumerate(self.app.slots) if not slot.mac),
            None,
        )
        if free_index is None:
            self.scan_status.setText("Нет свободных слотов")
            self.log("Нет свободных слотов: очистите слот или привяжите MAC вручную")
            return
        slot = self.app.slots[free_index]
        command = f"node {slot.node} mac {slot.strip} {mac}"
        if not self.link.send(command):
            self.log(f"Нет связи: {command}")
            return
        self.app.slots[free_index] = replace(slot, mac=mac, online=False)
        self._render_table()
        self._update_assign_state()
        self.log(f"MAC: узел {slot.node}, лента {slot.strip} -> {mac} (добавлено устройство)")
        self.scan_status.setText("Устройство добавлено; обновите таблицу")
        QTimer.singleShot(2500, self.refresh_devices)
        assigned = {item.mac for item in self.app.slots if item.mac}
        for index in range(self.found_combo.count()):
            candidate = self.found_combo.itemData(index)
            if candidate and candidate not in assigned:
                self.found_combo.setCurrentIndex(index)
                break

    def update_status(self, data: dict) -> None:
        nodes = data.get("nodes")
        if isinstance(nodes, list):
            self.app.update_nodes(nodes)
        else:
            strips = data.get("strips")
            if isinstance(strips, list):
                self.app.update_strips(strips)

        selected = self._selected_device()
        selected_key = (selected[0], selected[1]) if selected is not None else None

        self._render_table()
        self._restore_selection(selected_key)
        self._update_assign_state()

    def _render_table(self) -> None:
        all_slots = self.app.slots
        node_ble_count: dict[int, int] = {}
        for slot in all_slots:
            if slot.online:
                node_ble_count[slot.node] = node_ble_count.get(slot.node, 0) + 1

        visible = [s for s in all_slots if (s.online or not self.hide_offline.isChecked())]

        while self.device_table.rowCount() > len(visible):
            self.device_table.removeRow(self.device_table.rowCount() - 1)
        while self.device_table.rowCount() < len(visible):
            self.device_table.insertRow(self.device_table.rowCount())

        for row, slot in enumerate(visible):
            name = self.app.config.ble_names.get(slot.mac, "") if slot.mac else ""
            status = (
                "ONLINE"
                if slot.online
                else (
                    "STANDBY"
                    if (slot.node_online and node_ble_count.get(slot.node, 0) == 0)
                    else "OFFLINE"
                )
            )
            values = [
                name or slot.mac or "свободный слот",
                slot.mac or "—",
                status,
                str(slot.node),
                f"#{slot.strip}",
                slot.node_mac or "—",
            ]
            for column, value in enumerate(values):
                item = self.device_table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    self.device_table.setItem(row, column, item)
                item.setText(value)
                if column == 0:
                    item.setData(
                        Qt.ItemDataRole.UserRole, (slot.node, slot.strip, slot.mac)
                    )

        online = sum(1 for s in all_slots if s.online)
        standby_nodes = sum(
            1
            for node_id in {s.node for s in all_slots if s.node_online}
            if node_ble_count.get(node_id, 0) == 0
        )
        hidden = len(all_slots) - len(visible)
        text = f"Лент: {len(all_slots)}, online: {online}"
        if standby_nodes:
            text += f", standby-узлов: {standby_nodes}"
        if hidden:
            text += f", скрыто: {hidden}"
        self.devices_status.setText(text)

    def _restore_selection(self, selected_key: tuple[int, int] | None) -> None:
        if selected_key is None:
            return
        for row in range(self.device_table.rowCount()):
            item = self.device_table.item(row, 0)
            data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if isinstance(data, tuple) and data[:2] == selected_key:
                self.device_table.selectRow(row)
                break

    def _on_hide_offline_toggled(self, _checked: bool) -> None:
        selected = self._selected_device()
        selected_key = (selected[0], selected[1]) if selected is not None else None
        self._render_table()
        self._restore_selection(selected_key)

    def _manage_selected(self) -> None:
        device = self._selected_device()
        if device is None:
            return
        node_id, strip_id, mac = device
        index = next(
            (
                position
                for position, slot in enumerate(self.app.slots, start=1)
                if slot.node == node_id and slot.strip == strip_id
            ),
            None,
        )
        if index is None:
            return
        self.app.config = replace(self.app.config, target=index, target_mac=mac)
        self.on_change()
        self.target_changed.emit()
        self.log(f"Цель управления: узел {node_id}, лента {strip_id}")

    def _selected_device(self) -> tuple[int, int, str] | None:
        row = self.device_table.currentRow()
        if row < 0:
            return None
        item = self.device_table.item(row, 0)
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(data, tuple) or len(data) != 3:
            return None
        return data

    def _on_device_selected(self) -> None:
        device = self._selected_device()
        if device is None:
            self.device_name.clear()
        else:
            mac = device[2]
            self.device_name.setText(
                self.app.config.ble_names.get(mac, "") if mac else ""
            )
        self._update_assign_state()

    def _update_assign_state(self) -> None:
        device = self._selected_device()
        has_found = self.scan_list.currentItem() is not None
        self.assign_button.setEnabled(device is not None and has_found)
        self.clear_button.setEnabled(device is not None and bool(device[2]))
        self.save_name_button.setEnabled(device is not None and bool(device[2]))
        self.manage_button.setEnabled(device is not None)

    def _assign_mac(self) -> None:
        device = self._selected_device()
        item = self.scan_list.currentItem()
        if device is None or item is None:
            return
        node_id, strip_id, _old = device
        mac = item.data(Qt.ItemDataRole.UserRole)
        command = f"node {node_id} mac {strip_id} {mac}"
        if self.link.send(command):
            self.log(f"MAC: узел {node_id}, лента {strip_id} -> {mac}")
            self.scan_status.setText("MAC отправлен; обновите таблицу")
            QTimer.singleShot(2500, self.refresh_devices)
        else:
            self.log(f"Нет связи: {command}")

    def _clear_mac(self) -> None:
        device = self._selected_device()
        if device is None:
            return
        node_id, strip_id, _old = device
        command = f"node {node_id} mac clear {strip_id}"
        if self.link.send(command):
            self.log(f"MAC очищен: узел {node_id}, лента {strip_id}")
            self.scan_status.setText("Очистка отправлена; обновите таблицу")
            QTimer.singleShot(2500, self.refresh_devices)
        else:
            self.log(f"Нет связи: {command}")

    def _save_device_name(self) -> None:
        device = self._selected_device()
        if device is None:
            return
        _node_id, _strip_id, mac = device
        if not mac:
            self.log("Сначала назначьте MAC ленты")
            return
        name = " ".join(self.device_name.text().split())[:32]
        names = dict(self.app.config.ble_names)
        if name:
            names[mac] = name
        else:
            names.pop(mac, None)
        self.app.config = replace(self.app.config, ble_names=names)
        self.on_change()
        self.names_changed.emit()

        for row in range(self.device_table.rowCount()):
            item = self.device_table.item(row, 0)
            data = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
            if isinstance(data, tuple) and len(data) == 3 and data[2] == mac:
                name_item = self.device_table.item(row, 0)
                if name_item is not None:
                    name_item.setText(name or mac)
        self.log(f"Имя для {mac}: {name or 'удалено'}")

    # ---------- имена и сервис ----------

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
