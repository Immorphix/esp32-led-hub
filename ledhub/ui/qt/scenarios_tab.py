"""Вкладка «Сценарии»: ночной режим и заготовка PIR-сценария."""

from __future__ import annotations

from dataclasses import replace
from datetime import time

from PySide6.QtCore import Signal

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui import theme


def _parse_time(text: str) -> time | None:
    try:
        return time.fromisoformat(text.strip())
    except ValueError:
        return None


class ScenariosTab(QWidget):
    test_motion_requested = Signal()

    def __init__(self, app, on_change, log, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self.on_change = on_change
        self.log = log
        night = app.config.scenarios.night
        motion = app.config.scenarios.motion
        self._night_color = night.color
        self._s1_color = motion.s1_color
        self._s2_color = motion.s2_color
        self._build()
        self._load()

    # ---------- построение ----------

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.addWidget(self._build_night())
        layout.addWidget(self._build_motion())

        row = QHBoxLayout()
        save = QPushButton("Сохранить настройки")
        save.clicked.connect(self._save)
        row.addWidget(save)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)

    def _build_night(self) -> QGroupBox:
        box = QGroupBox("Ночной режим")
        grid = QGridLayout(box)
        self.night_enabled = QCheckBox("Включить ночной режим")
        grid.addWidget(self.night_enabled, 0, 0, 1, 4)

        grid.addWidget(QLabel("Работает с:"), 1, 0)
        self.night_start = QLineEdit()
        self.night_start.setMaximumWidth(80)
        grid.addWidget(self.night_start, 1, 1)
        grid.addWidget(QLabel("до:"), 1, 2)
        self.night_end = QLineEdit()
        self.night_end.setMaximumWidth(80)
        grid.addWidget(self.night_end, 1, 3)

        grid.addWidget(QLabel("Для ленты:"), 2, 0)
        self.night_target = QComboBox()
        self.night_target.addItem("Обе ленты", 0)
        self.night_target.addItem("Лента 1", 1)
        self.night_target.addItem("Лента 2", 2)
        grid.addWidget(self.night_target, 2, 1)

        grid.addWidget(QLabel("Цвет:"), 2, 2)
        self.night_color_button = QPushButton()
        self.night_color_button.clicked.connect(
            lambda: self._pick_color(self._night_color, self._set_night_color)
        )
        grid.addWidget(self.night_color_button, 2, 3)

        grid.addWidget(QLabel("Яркость (%):"), 3, 0)
        self.night_bright = QSpinBox()
        self.night_bright.setRange(1, 100)
        grid.addWidget(self.night_bright, 3, 1)
        return box

    def _build_motion(self) -> QGroupBox:
        box = QGroupBox("Датчик движения (PIR)")
        grid = QGridLayout(box)
        self.motion_enabled = QCheckBox("Включить сценарий движения")
        grid.addWidget(self.motion_enabled, 0, 0, 1, 4)

        grid.addWidget(QLabel("Общее время (сек):"), 1, 0)
        self.motion_time = QSpinBox()
        self.motion_time.setRange(5, 300)
        grid.addWidget(self.motion_time, 1, 1)

        grid.addWidget(QLabel("Для ленты:"), 1, 2)
        self.motion_target = QComboBox()
        self.motion_target.addItem("Обе ленты", 0)
        self.motion_target.addItem("Лента 1", 1)
        self.motion_target.addItem("Лента 2", 2)
        grid.addWidget(self.motion_target, 1, 3)

        grid.addWidget(QLabel("Лента 1: затухание (сек):"), 2, 0)
        self.s1_fade = QSpinBox()
        self.s1_fade.setRange(1, 60)
        grid.addWidget(self.s1_fade, 2, 1)
        self.s1_color_button = QPushButton()
        self.s1_color_button.clicked.connect(
            lambda: self._pick_color(self._s1_color, self._set_s1_color)
        )
        grid.addWidget(self.s1_color_button, 2, 2)

        grid.addWidget(QLabel("Лента 2: затухание (сек):"), 3, 0)
        self.s2_fade = QSpinBox()
        self.s2_fade.setRange(1, 60)
        grid.addWidget(self.s2_fade, 3, 1)
        self.s2_color_button = QPushButton()
        self.s2_color_button.clicked.connect(
            lambda: self._pick_color(self._s2_color, self._set_s2_color)
        )
        grid.addWidget(self.s2_color_button, 3, 2)

        hint = QLabel(
            "PIR на текущем стенде не подключён: настройки сохраняются; "
            "кнопка ниже проигрывает сценарий вручную."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        grid.addWidget(hint, 4, 0, 1, 4)

        self.test_motion = QPushButton("Тест движения")
        self.test_motion.clicked.connect(lambda: self.test_motion_requested.emit())
        grid.addWidget(self.test_motion, 5, 0, 1, 2)
        return box

    # ---------- данные ----------

    def _load(self) -> None:
        night = self.app.config.scenarios.night
        motion = self.app.config.scenarios.motion
        self.night_enabled.setChecked(night.enabled)
        self.night_start.setText(night.start)
        self.night_end.setText(night.end)
        self.night_target.setCurrentIndex(max(0, self.night_target.findData(night.target)))
        self.night_bright.setValue(night.bright)
        self._set_night_color(night.color, save=False)

        self.motion_enabled.setChecked(motion.enabled)
        self.motion_time.setValue(motion.total_time)
        self.motion_target.setCurrentIndex(max(0, self.motion_target.findData(motion.target)))
        self.s1_fade.setValue(motion.s1_fade)
        self.s2_fade.setValue(motion.s2_fade)
        self._set_s1_color(motion.s1_color, save=False)
        self._set_s2_color(motion.s2_color, save=False)

    def _save(self) -> None:
        start = _parse_time(self.night_start.text())
        end = _parse_time(self.night_end.text())
        if start is None or end is None:
            self.log("Ночной режим: время должно быть в формате ЧЧ:ММ")
            return
        scenarios = self.app.config.scenarios
        night = replace(
            scenarios.night,
            enabled=self.night_enabled.isChecked(),
            start=start.strftime("%H:%M"),
            end=end.strftime("%H:%M"),
            target=int(self.night_target.currentData()),
            color=self._night_color,
            bright=self.night_bright.value(),
        )
        motion = replace(
            scenarios.motion,
            enabled=self.motion_enabled.isChecked(),
            total_time=self.motion_time.value(),
            target=int(self.motion_target.currentData()),
            s1_fade=self.s1_fade.value(),
            s1_color=self._s1_color,
            s2_fade=self.s2_fade.value(),
            s2_color=self._s2_color,
        )
        self.app.config = replace(
            self.app.config, scenarios=replace(scenarios, night=night, motion=motion)
        )
        self.on_change()
        self.log("Сценарии сохранены")

    # ---------- цвета ----------

    def _pick_color(self, current: tuple[int, int, int], apply) -> None:
        color = QColorDialog.getColor(QColor(*current), self, "Цвет сценария")
        if color.isValid():
            apply((color.red(), color.green(), color.blue()))

    def _style_color_button(self, button: QPushButton, rgb: tuple[int, int, int]) -> None:
        color = theme.to_hex(rgb)
        text = theme.contrast_text(rgb)
        button.setText(color)
        button.setStyleSheet(
            f"background: {color}; color: {text}; border: 1px solid #555;"
        )

    def _set_night_color(self, rgb: tuple[int, int, int], save: bool = True) -> None:
        self._night_color = rgb
        self._style_color_button(self.night_color_button, rgb)
        if save:
            self._save()

    def _set_s1_color(self, rgb: tuple[int, int, int], save: bool = True) -> None:
        self._s1_color = rgb
        self._style_color_button(self.s1_color_button, rgb)
        if save:
            self._save()

    def _set_s2_color(self, rgb: tuple[int, int, int], save: bool = True) -> None:
        self._s2_color = rgb
        self._style_color_button(self.s2_color_button, rgb)
        if save:
            self._save()
