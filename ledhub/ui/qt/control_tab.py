"""Вкладка «Управление»: статус, цель, питание, яркость, цвет."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...hardware.link import LinkState
from ...ui import theme


class ControlTab(QWidget):
    mic_toggle_requested = Signal()
    fade_requested = Signal(int)
    cycle_requested = Signal(int)
    animation_stop_requested = Signal()
    manual_command = Signal()

    def __init__(self, app, link, on_change, log, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self.link = link
        self.on_change = on_change
        self.log = log
        self._updating = False
        self._bright_timer = QTimer(self)
        self._bright_timer.setSingleShot(True)
        self._bright_timer.setInterval(150)
        self._bright_timer.timeout.connect(self._send_brightness)
        self._color_timer = QTimer(self)
        self._color_timer.setSingleShot(True)
        self._color_timer.setInterval(150)
        self._color_timer.timeout.connect(self._send_color)
        self._build()
        self.sync_from_app()

    # ---------- построение ----------

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.port_label = QLabel("Порт: поиск…")
        self.port_label.setObjectName("muted")
        self.port_label.setWordWrap(True)
        top.addWidget(self.port_label, 1)
        self.reconnect_button = QPushButton("Переподключить")
        self.reconnect_button.clicked.connect(self._reconnect)
        top.addWidget(self.reconnect_button)
        self.refresh_button = QPushButton("Обновить статус")
        self.refresh_button.clicked.connect(self._refresh)
        top.addWidget(self.refresh_button)
        layout.addLayout(top)

        status_row = QHBoxLayout()
        self.slots_label = QLabel("Ленты: нет данных")
        self.slots_label.setStyleSheet(f"color: {theme.MUTED};")
        self.slots_label.setWordWrap(True)
        status_row.addWidget(self.slots_label, 1)
        layout.addLayout(status_row)

        layout.addWidget(self._build_target())
        layout.addWidget(self._build_voice())

        self.power = QCheckBox("Питание ВКЛ")
        self.power.stateChanged.connect(self._apply_power)
        layout.addWidget(self.power)

        layout.addWidget(self._build_brightness())
        layout.addWidget(self._build_color())
        layout.addWidget(self._build_animation())

        self.log_view = QTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(110)
        layout.addWidget(self.log_view)
        layout.addStretch(1)

    def _build_target(self) -> QGroupBox:
        box = QGroupBox("Цель")
        row = QHBoxLayout(box)
        self.target_combo = QComboBox()
        self.target_combo.addItem("Все ленты", 0)
        self.target_combo.currentIndexChanged.connect(self._on_target_changed)
        row.addWidget(self.target_combo, 1)
        return box

    def _build_brightness(self) -> QGroupBox:
        box = QGroupBox("Яркость")
        row = QHBoxLayout(box)
        self.bright = QSlider(Qt.Orientation.Horizontal)
        self.bright.setRange(0, 100)
        self.bright.valueChanged.connect(self._on_brightness_changed)
        self.bright_label = QLabel("100%")
        self.bright_label.setMinimumWidth(42)
        row.addWidget(self.bright, 1)
        row.addWidget(self.bright_label)
        return box

    def _build_color(self) -> QGroupBox:
        box = QGroupBox("Цвет")
        grid = QGridLayout(box)
        self.r_slider = self._channel_slider(grid, 0, "R")
        self.g_slider = self._channel_slider(grid, 1, "G")
        self.b_slider = self._channel_slider(grid, 2, "B")

        self.swatch = QFrame()
        self.swatch.setFixedSize(60, 30)
        self.swatch.setStyleSheet("background: #ffbe6e; border: 1px solid #555;")
        grid.addWidget(self.swatch, 0, 3, 3, 1)

        presets = QHBoxLayout()
        for name, rgb in theme.PRESETS:
            button = QPushButton(name)
            color = theme.to_hex(rgb)
            text = theme.contrast_text(rgb)
            button.setStyleSheet(
                f"background: {color}; color: {text}; border: 1px solid #555;"
            )
            button.clicked.connect(lambda _checked=False, value=rgb: self._apply_preset(value))
            presets.addWidget(button)
        grid.addLayout(presets, 3, 0, 1, 4)
        return box

    def _channel_slider(self, grid: QGridLayout, row: int, name: str) -> QSlider:
        grid.addWidget(QLabel(name), row, 0)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 255)
        slider.valueChanged.connect(self._on_color_changed)
        label = QLabel("0")
        label.setMinimumWidth(34)
        slider.valueChanged.connect(lambda value, target=label: target.setText(str(value)))
        grid.addWidget(slider, row, 1)
        grid.addWidget(label, row, 2)
        return slider

    def _build_voice(self) -> QGroupBox:
        box = QGroupBox("Голосовое управление")
        row = QHBoxLayout(box)
        self.mic_button = QPushButton("🎤 Включить микрофон")
        self.mic_button.clicked.connect(lambda: self.mic_toggle_requested.emit())
        row.addWidget(self.mic_button)
        self.voice_status = QLabel("Микрофон выключен")
        self.voice_status.setObjectName("muted")
        row.addWidget(self.voice_status, 1)
        self.voice_last = QLabel("—")
        self.voice_last.setObjectName("muted")
        row.addWidget(self.voice_last)
        return box

    def _build_animation(self) -> QGroupBox:
        box = QGroupBox("Анимации")
        row = QHBoxLayout(box)
        fade = QPushButton("Затухание 10 с")
        fade.clicked.connect(lambda: self.fade_requested.emit(self._target()))
        cycle = QPushButton("Перелив")
        cycle.clicked.connect(lambda: self.cycle_requested.emit(self._target()))
        stop = QPushButton("Стоп")
        stop.clicked.connect(lambda: self.animation_stop_requested.emit())
        for button in (fade, cycle, stop):
            row.addWidget(button)
        row.addStretch(1)
        return box

    # ---------- действия ----------

    def _target(self) -> int:
        data = self.target_combo.currentData()
        try:
            return int(data)
        except (TypeError, ValueError):
            return 0

    def _rgb(self) -> tuple[int, int, int]:
        return (self.r_slider.value(), self.g_slider.value(), self.b_slider.value())

    def _apply_power(self, _state: int) -> None:
        if self._updating:
            return
        self.manual_command.emit()
        on = self.power.isChecked()
        self.app.set_power(self._target(), on)
        self.log(f"Питание: {'ВКЛ' if on else 'ВЫКЛ'}")
        self.on_change()

    def _on_brightness_changed(self, value: int) -> None:
        self.bright_label.setText(f"{value}%")
        if not self._updating:
            self._bright_timer.start()

    def _send_brightness(self) -> None:
        if self._updating:
            return
        self.manual_command.emit()
        value = self.bright.value()
        self.app.set_brightness(self._target(), value)
        self.log(f"Яркость: {value}%")
        self.on_change()

    def _on_color_changed(self, _value: int) -> None:
        rgb = self._rgb()
        self.swatch.setStyleSheet(
            f"background: {theme.to_hex(rgb)}; border: 1px solid #555;"
        )
        if not self._updating:
            self._color_timer.start()

    def _send_color(self) -> None:
        if self._updating:
            return
        self.manual_command.emit()
        rgb = self._rgb()
        self.app.set_color(self._target(), rgb)
        self.log(f"Цвет: {rgb}")
        self.on_change()

    def _apply_preset(self, rgb: tuple[int, int, int]) -> None:
        self.manual_command.emit()
        self._updating = True
        self.r_slider.setValue(rgb[0])
        self.g_slider.setValue(rgb[1])
        self.b_slider.setValue(rgb[2])
        self._updating = False
        self.swatch.setStyleSheet(
            f"background: {theme.to_hex(rgb)}; border: 1px solid #555;"
        )
        self.app.set_color(self._target(), rgb)
        self.on_change()

    def _on_target_changed(self, _index: int) -> None:
        if self._updating:
            return
        self.manual_command.emit()
        target = self._target()
        mac = ""
        if 0 < target <= len(self.app.slots):
            mac = self.app.slots[target - 1].mac
        self.app.config = replace(self.app.config, target=target, target_mac=mac)
        self.sync_from_app()
        self.on_change()

    def _reconnect(self) -> None:
        self.log("Переподключение…")
        self.link.reconnect()

    def _refresh(self) -> None:
        self.app.request_status()

    # ---------- обновление извне ----------

    def sync_from_app(self) -> None:
        self._updating = True
        try:
            target = self.app.config.target
            position = self.target_combo.findData(target)
            self.target_combo.setCurrentIndex(position if position >= 0 else 0)
            state = self.app.slot_state(target)
            self.power.setChecked(state.power)
            self.bright.setValue(state.bright)
            self.bright_label.setText(f"{state.bright}%")
            self.r_slider.setValue(state.rgb[0])
            self.g_slider.setValue(state.rgb[1])
            self.b_slider.setValue(state.rgb[2])
            self.swatch.setStyleSheet(
                f"background: {theme.to_hex(state.rgb)}; border: 1px solid #555;"
            )
        finally:
            self._updating = False

    def refresh_slots(self) -> None:
        """Пересобирает список реальных лент из app.slots (status json)."""
        self._updating = True
        try:
            target = self.app.config.target
            self.target_combo.clear()
            self.target_combo.addItem("Все ленты", 0)
            for index, slot in enumerate(self.app.slots, start=1):
                self.target_combo.addItem(self._slot_title(index, slot), index)
            position = self.target_combo.findData(target)
            self.target_combo.setCurrentIndex(position if position >= 0 else 0)
        finally:
            self._updating = False
        self._update_slots_label()
        self.sync_from_app()

    def refresh_names(self) -> None:
        self.refresh_slots()

    def _slot_name(self, index: int, slot) -> str:
        name = self.app.config.ble_names.get(slot.mac, "") if slot.mac else ""
        if not name:
            names = list(self.app.config.strip_names)
            name = names[index - 1] if index <= len(names) else ""
        return name

    def _slot_title(self, index: int, slot) -> str:
        name = self._slot_name(index, slot)
        label = name or slot.mac or "без MAC"
        mark = "ONLINE" if slot.online else "OFFLINE"
        return f"{index}. {label} — {mark} (узел {slot.node}, слот {slot.strip})"

    def _update_slots_label(self) -> None:
        if not self.app.slots:
            self.slots_label.setText("Ленты: нет данных — нажмите «Обновить статус»")
            self.slots_label.setStyleSheet(f"color: {theme.MUTED};")
            return
        lines = [
            self._slot_title(index, slot)
            for index, slot in enumerate(self.app.slots, start=1)
        ]
        self.slots_label.setText("\n".join(lines))
        self.slots_label.setStyleSheet("")

    def set_link_state(self, state: LinkState) -> None:
        if state.connected:
            text = f"{state.port} — подключено (скорость {state.baud})"
            self.port_label.setStyleSheet(f"color: {theme.OK};")
        else:
            text = state.message or "нет связи"
            self.port_label.setStyleSheet(f"color: {theme.MUTED};")
        self.port_label.setText(f"Порт: {text}")

    def set_voice_status(self, text: str, error: bool = False) -> None:
        self.voice_status.setText(text)
        self.voice_status.setStyleSheet(f"color: {theme.ERROR};" if error else "")

    def set_voice_running(self, running: bool) -> None:
        self.mic_button.setText(
            "🛑 Выключить микрофон" if running else "🎤 Включить микрофон"
        )

    def set_voice_last(self, text: str) -> None:
        self.voice_last.setText(f"«{text}»" if text else "—")
