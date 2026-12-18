"""Редактор пользовательских сценариев: выбор лент и карточки шагов.

Чистый Qt-слой без знания о приложении: TargetPicker собирает цели,
StepCard редактирует один ScenarioStep. Связка со вкладкой — позже.
"""

from __future__ import annotations

from uuid import uuid4

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...config import MAX_SCENARIO_STEPS, ScenarioStep, UserScenario
from ...ui import theme


_KIND_ITEMS: tuple[tuple[str, str], ...] = (
    ("Цвет", "color"),
    ("Яркость", "brightness"),
    ("Включить/выключить", "power"),
    ("Пауза", "pause"),
    ("Мигание", "blink"),
)

_KIND_HINTS: dict[str, str] = {
    "color": "Плавно перейдёт к цвету; лента включится автоматически.",
    "brightness": "Изменит только яркость (лента включится автоматически).",
    "power": "При выключении переход работает как плавное затухание; включение мгновенное.",
    "pause": "Ничего не менять указанное время.",
    "blink": "",
}


def format_seconds(value: float) -> str:
    """2.0 -> '2 с', 2.5 -> '2.5 с'."""
    text = f"{value:.1f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text} с"


class TargetPicker(QWidget):
    """Выбор лент, к которым применяется сценарий."""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._checks: dict[str, QCheckBox] = {}
        self._order: list[str] = []
        self._updating = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.all_check = QCheckBox("Все ленты (включая будущие)")
        layout.addWidget(self.all_check)

        self._slots_box = QWidget()
        self._slots_layout = QVBoxLayout(self._slots_box)
        self._slots_layout.setContentsMargins(16, 0, 0, 0)
        layout.addWidget(self._slots_box)

        self._empty_label = QLabel(
            "Нет данных о лентах — подключите шлюз и обновите статус"
        )
        self._empty_label.setObjectName("muted")
        self._empty_label.setWordWrap(True)
        self._empty_label.setVisible(False)
        layout.addWidget(self._empty_label)

        self.all_check.toggled.connect(self._on_all_toggled)

    # ---------- данные лент ----------

    def set_slots(self, slots, selected: tuple[str, ...] | None = None) -> None:
        """Перестраивает список конкретных лент из app.slots."""
        saved = self.selected_targets() if selected is None else tuple(selected)

        while self._slots_layout.count():
            item = self._slots_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._checks.clear()
        self._order.clear()

        known: set[str] = set()
        for slot in slots:
            target_id = (
                f"mac:{slot.mac.lower()}"
                if slot.mac
                else f"node:{slot.node}:{slot.strip}"
            )
            text = f"Узел {slot.node}, слот {slot.strip}"
            if slot.mac:
                text += f" · {slot.mac}"
            if slot.online:
                text += " · ONLINE"
            else:
                text += " · OFFLINE"
            self._add_slot_check(target_id, text)
            known.add(target_id)

        for target in saved:
            if target != "all" and target not in known:
                self._add_slot_check(target, f"{target} · не найдено")

        self._empty_label.setVisible(not slots)
        self.set_targets(saved if saved else ("all",))

    def _add_slot_check(self, target_id: str, text: str) -> None:
        box = QCheckBox(text)
        box.toggled.connect(self._on_slot_toggled)
        self._checks[target_id] = box
        self._order.append(target_id)
        self._slots_layout.addWidget(box)

    def set_targets(self, targets: tuple[str, ...]) -> None:
        """Выставляет отметки чекбоксов без эмита changed."""
        self._updating = True
        blocker = QSignalBlocker(self.all_check)
        try:
            if "all" in targets or not targets:
                self.all_check.setChecked(True)
            else:
                self.all_check.setChecked(False)
            for key, box in self._checks.items():
                box.setChecked(key in targets)
            enabled = not self.all_check.isChecked()
            for box in self._checks.values():
                box.setEnabled(enabled)
        finally:
            del blocker
            self._updating = False

    def clear_selection(self) -> None:
        """Снять все отметки без эмита changed (для легаси-режима встроенных сценариев)."""
        self._updating = True
        blocker = QSignalBlocker(self.all_check)
        try:
            self.all_check.setChecked(False)
            for box in self._checks.values():
                box.setChecked(False)
                box.setEnabled(True)
        finally:
            del blocker
            self._updating = False

    def selected_targets(self) -> tuple[str, ...]:
        """Кортеж целей: ("all",) или ключи отмеченных лент."""
        if self.all_check.isChecked():
            return ("all",)
        return tuple(key for key in self._order if self._checks[key].isChecked())

    # ---------- сигналы ----------

    def _on_all_toggled(self, checked: bool) -> None:
        if self._updating:
            return
        for box in self._checks.values():
            box.setEnabled(not checked)
        self.changed.emit()

    def _on_slot_toggled(self, _checked: bool) -> None:
        if self._updating:
            return
        self.changed.emit()


class StepCard(QFrame):
    """Карточка одного шага сценария."""

    changed = Signal()
    up_requested = Signal()
    down_requested = Signal()
    duplicate_requested = Signal()
    remove_requested = Signal()

    def __init__(self, step: ScenarioStep | None = None, parent=None) -> None:
        super().__init__(parent)
        self._rgb = list(step.rgb) if step else [255, 190, 110]
        self._updating = False
        self._build()
        self.set_step(step or ScenarioStep())

    # ---------- построение ----------

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.title_label = QLabel("Шаг")
        self.title_label.setStyleSheet("font-weight: 600;")
        top.addWidget(self.title_label)
        top.addStretch(1)

        self.kind_combo = QComboBox()
        for label, kind in _KIND_ITEMS:
            self.kind_combo.addItem(label, kind)
        self.kind_combo.setObjectName("kind_combo")
        top.addWidget(self.kind_combo)

        self.btn_up = QPushButton("↑")
        self.btn_up.setObjectName("btn_up")
        self.btn_up.setToolTip("Выше")
        self.btn_up.clicked.connect(lambda: self.up_requested.emit())
        top.addWidget(self.btn_up)

        self.btn_down = QPushButton("↓")
        self.btn_down.setObjectName("btn_down")
        self.btn_down.setToolTip("Ниже")
        self.btn_down.clicked.connect(lambda: self.down_requested.emit())
        top.addWidget(self.btn_down)

        self.btn_dup = QPushButton("⧉")
        self.btn_dup.setObjectName("btn_dup")
        self.btn_dup.setToolTip("Дублировать")
        self.btn_dup.clicked.connect(lambda: self.duplicate_requested.emit())
        top.addWidget(self.btn_dup)

        self.btn_del = QPushButton("✕")
        self.btn_del.setObjectName("btn_del")
        self.btn_del.setToolTip("Удалить шаг")
        self.btn_del.clicked.connect(lambda: self.remove_requested.emit())
        top.addWidget(self.btn_del)

        layout.addLayout(top)

        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 4, 0, 0)

        self.color_label = QLabel("Цвет:")
        self.color_button = QPushButton()
        self.color_button.clicked.connect(self._pick_color)
        grid.addWidget(self.color_label, 0, 0)
        grid.addWidget(self.color_button, 0, 1)

        self.bright_label = QLabel("Яркость, %:")
        self.bright_spin = QSpinBox()
        self.bright_spin.setRange(0, 100)
        grid.addWidget(self.bright_label, 0, 2)
        grid.addWidget(self.bright_spin, 0, 3)

        self.duration_label = QLabel("Длительность, с:")
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(0.1, 600.0)
        self.duration_spin.setSingleStep(0.1)
        self.duration_spin.setDecimals(1)
        self.duration_spin.setSuffix(" с")
        grid.addWidget(self.duration_label, 1, 0)
        grid.addWidget(self.duration_spin, 1, 1)

        self.transition_label = QLabel("Переход, с:")
        self.transition_label.setToolTip("плавно за это время в начале шага")
        self.transition_spin = QDoubleSpinBox()
        self.transition_spin.setRange(0.0, 600.0)
        self.transition_spin.setSingleStep(0.1)
        self.transition_spin.setDecimals(1)
        self.transition_spin.setSuffix(" с")
        grid.addWidget(self.transition_label, 1, 2)
        grid.addWidget(self.transition_spin, 1, 3)

        self.power_label = QLabel("Питание:")
        self.power_combo = QComboBox()
        self.power_combo.addItem("Включить", True)
        self.power_combo.addItem("Выключить", False)
        grid.addWidget(self.power_label, 2, 0)
        grid.addWidget(self.power_combo, 2, 1)

        self.count_label = QLabel("Вспышек:")
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 20)
        grid.addWidget(self.count_label, 2, 2)
        grid.addWidget(self.count_spin, 2, 3)

        self.period_label = QLabel("Период, с:")
        self.period_spin = QDoubleSpinBox()
        self.period_spin.setRange(0.1, 10.0)
        self.period_spin.setSingleStep(0.1)
        self.period_spin.setDecimals(1)
        self.period_spin.setSuffix(" с")
        grid.addWidget(self.period_label, 3, 0)
        grid.addWidget(self.period_spin, 3, 1)

        self.blink_info = QLabel()
        self.blink_info.setObjectName("muted")
        grid.addWidget(self.blink_info, 3, 2, 1, 2)

        layout.addWidget(grid_host)

        self.hint_label = QLabel()
        self.hint_label.setObjectName("muted")
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        self._kind_widgets: dict[str, list[QWidget]] = {
            "color": [
                self.color_label, self.color_button,
                self.bright_label, self.bright_spin,
                self.duration_label, self.duration_spin,
                self.transition_label, self.transition_spin,
            ],
            "brightness": [
                self.bright_label, self.bright_spin,
                self.duration_label, self.duration_spin,
                self.transition_label, self.transition_spin,
            ],
            "power": [
                self.power_label, self.power_combo,
                self.duration_label, self.duration_spin,
                self.transition_label, self.transition_spin,
            ],
            "pause": [self.duration_label, self.duration_spin],
            "blink": [
                self.color_label, self.color_button,
                self.bright_label, self.bright_spin,
                self.count_label, self.count_spin,
                self.period_label, self.period_spin,
            ],
        }

        for spin in (
            self.bright_spin, self.duration_spin, self.transition_spin,
            self.count_spin, self.period_spin,
        ):
            spin.valueChanged.connect(self._on_field_changed)
        for combo in (self.kind_combo, self.power_combo):
            combo.currentIndexChanged.connect(self._on_field_changed)

    # ---------- цвет ----------

    def _pick_color(self) -> None:
        color = QColorDialog.getColor(QColor(*self._rgb), self, "Цвет шага")
        if not color.isValid():
            return
        self._rgb = [color.red(), color.green(), color.blue()]
        self._style_color_button()
        self._emit_changed()

    def _style_color_button(self) -> None:
        rgb = tuple(self._rgb)
        hex_color = theme.to_hex(rgb)
        text = theme.contrast_text(rgb)
        self.color_button.setText(hex_color)
        self.color_button.setStyleSheet(
            f"background: {hex_color}; color: {text}; border: 1px solid #555;"
        )

    # ---------- видимость по kind ----------

    def set_number(self, number: int) -> None:
        self.title_label.setText(f"Шаг {number}")

    def _apply_kind_visibility(self) -> None:
        kind = self.kind_combo.currentData()
        for widgets in self._kind_widgets.values():
            for widget in widgets:
                widget.setVisible(False)
        for widget in self._kind_widgets.get(kind, []):
            widget.setVisible(True)

        self.blink_info.setVisible(kind == "blink")

        hint = _KIND_HINTS.get(kind, "")
        self.hint_label.setText(hint)
        self.hint_label.setVisible(bool(hint))

        self.transition_spin.setEnabled(
            kind != "power" or not bool(self.power_combo.currentData())
        )
        self._update_blink_info()

    def _update_blink_info(self) -> None:
        total = self.count_spin.value() * self.period_spin.value()
        self.blink_info.setText(f"Итого: {format_seconds(total)}")

    # ---------- данные ----------

    def set_step(self, step: ScenarioStep) -> None:
        self._updating = True
        try:
            position = self.kind_combo.findData(step.kind)
            self.kind_combo.setCurrentIndex(position if position >= 0 else 0)
            self._rgb = list(step.rgb)
            self._style_color_button()
            self.bright_spin.setValue(step.bright)
            self.duration_spin.setValue(step.duration_sec)
            self.transition_spin.setMaximum(self.duration_spin.value())
            self.transition_spin.setValue(step.transition_sec)
            self.power_combo.setCurrentIndex(0 if step.power else 1)
            self.count_spin.setValue(step.count)
            self.period_spin.setValue(step.period_sec)
            self._apply_kind_visibility()
        finally:
            self._updating = False

    def step(self) -> ScenarioStep:
        kind = self.kind_combo.currentData()
        duration = round(self.duration_spin.value(), 1)
        transition = 0.0
        if kind not in ("pause", "blink"):
            transition = min(round(self.transition_spin.value(), 1), duration)
        if kind == "blink":
            duration = round(self.count_spin.value() * self.period_spin.value(), 1)
        return ScenarioStep(
            kind=kind,
            rgb=tuple(self._rgb),
            bright=self.bright_spin.value(),
            power=bool(self.power_combo.currentData()),
            duration_sec=duration,
            transition_sec=transition,
            count=self.count_spin.value(),
            period_sec=round(self.period_spin.value(), 1),
        )

    # ---------- сигналы ----------

    def _on_field_changed(self, *_args) -> None:
        if self._updating:
            return
        self.transition_spin.setMaximum(self.duration_spin.value())
        self._apply_kind_visibility()
        self.changed.emit()

    def _emit_changed(self) -> None:
        if not self._updating:
            self.changed.emit()


def _format_ms(ms: int) -> str:
    """Миллисекунды -> 'мм:сс'."""
    return f"{ms // 60000}:{(ms % 60000) // 1000:02d}"


def _kind_title(kind: str) -> str:
    return {
        "color": "Цвет",
        "brightness": "Яркость",
        "power": "Питание",
        "pause": "Пауза",
        "blink": "Мигание",
    }.get(kind, kind)


def _default_step(kind: str) -> ScenarioStep:
    """Дефолтный шаг для быстрой кнопки добавления."""
    if kind == "brightness":
        return ScenarioStep(
            kind="brightness", bright=80, duration_sec=2.0, transition_sec=0.0
        )
    if kind == "blink":
        return ScenarioStep(
            kind="blink",
            rgb=(255, 255, 255),
            bright=100,
            count=3,
            period_sec=0.5,
            duration_sec=1.5,
            transition_sec=0.0,
        )
    if kind == "pause":
        return ScenarioStep(kind="pause", duration_sec=1.0, transition_sec=0.0)
    if kind == "power":
        return ScenarioStep(
            kind="power", power=True, duration_sec=2.0, transition_sec=0.0
        )
    return ScenarioStep(
        kind="color", rgb=(255, 190, 110), bright=100, duration_sec=2.0,
        transition_sec=0.0,
    )


class ScenarioEditor(QWidget):
    """Полный редактор пользовательского сценария: кнопки, форма, карточки."""

    changed = Signal()
    run_requested = Signal(object, bool)  # (scenario, dry_run)
    stop_requested = Signal()
    error_occurred = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._updating = False
        self._scenario_id = ""
        self._cards: list[StepCard] = []
        self._timeline_segments: list[QFrame] = []
        self._timeline_colors: list[str] = []
        self._slots = []

        layout = QVBoxLayout(self)

        # Верхняя строка кнопок — вне отключаемой формы.
        buttons_row = QHBoxLayout()
        self.run_button = QPushButton("▶ Запустить")
        self.run_button.setObjectName("btn_run")
        self.preview_button = QPushButton("▶ Предпросмотр")
        self.preview_button.setObjectName("btn_preview")
        self.stop_button = QPushButton("■ Стоп")
        self.stop_button.setObjectName("btn_stop")
        self.stop_button.setEnabled(False)
        buttons_row.addWidget(self.run_button)
        buttons_row.addWidget(self.preview_button)
        buttons_row.addWidget(self.stop_button)
        buttons_row.addStretch(1)
        layout.addLayout(buttons_row)

        self.run_button.clicked.connect(lambda: self._request_run(False))
        self.preview_button.clicked.connect(lambda: self._request_run(True))
        self.stop_button.clicked.connect(self.stop_requested.emit)

        # Форма (отключается на время выполнения).
        self.form_area = QWidget()
        form_layout = QVBoxLayout(self.form_area)

        name_row = QHBoxLayout()
        name_label = QLabel("Название:")
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("scenario_name")
        self.name_edit.setMaxLength(32)
        name_row.addWidget(name_label)
        name_row.addWidget(self.name_edit, 1)
        form_layout.addLayout(name_row)

        targets_group = QGroupBox("Ленты сценария")
        targets_layout = QVBoxLayout(targets_group)
        self.target_picker = TargetPicker()
        targets_layout.addWidget(self.target_picker)
        form_layout.addWidget(targets_group)

        repeat_row = QHBoxLayout()
        repeat_label = QLabel("Повтор:")
        self.repeat_combo = QComboBox()
        self.repeat_combo.addItem("Один раз", "once")
        self.repeat_combo.addItem("Повторить N раз", "count")
        self.repeat_combo.addItem("Бесконечно", "forever")
        self.repeat_spin = QSpinBox()
        self.repeat_spin.setRange(1, 999)
        repeat_row.addWidget(repeat_label)
        repeat_row.addWidget(self.repeat_combo)
        repeat_row.addWidget(self.repeat_spin)
        repeat_row.addStretch(1)
        form_layout.addLayout(repeat_row)

        self.summary_label = QLabel()
        self.summary_label.setObjectName("muted")
        form_layout.addWidget(self.summary_label)

        self.timeline_widget = QWidget()
        self.timeline_layout = QHBoxLayout(self.timeline_widget)
        self.timeline_layout.setContentsMargins(0, 0, 0, 0)
        self.timeline_layout.setSpacing(2)
        self.timeline_widget.setFixedHeight(16)
        form_layout.addWidget(self.timeline_widget)

        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(8)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        form_layout.addWidget(self.progress_bar)

        self.progress_label = QLabel("")
        self.progress_label.setObjectName("muted")
        form_layout.addWidget(self.progress_label)

        steps_header = QHBoxLayout()
        self.steps_count_label = QLabel("Шагов: 0")
        steps_header.addWidget(self.steps_count_label)
        steps_header.addStretch(1)
        self.add_color_button = QPushButton("+ Цвет")
        self.add_bright_button = QPushButton("+ Яркость")
        self.add_blink_button = QPushButton("+ Мигание")
        self.add_pause_button = QPushButton("+ Пауза")
        self.add_power_button = QPushButton("+ Питание")
        for button in (
            self.add_color_button, self.add_bright_button, self.add_blink_button,
            self.add_pause_button, self.add_power_button,
        ):
            steps_header.addWidget(button)
        form_layout.addLayout(steps_header)

        self.steps_area = QScrollArea()
        self.steps_area.setWidgetResizable(True)
        self.steps_area.setMinimumHeight(220)
        self.steps_container = QWidget()
        self.steps_layout = QVBoxLayout(self.steps_container)
        self.steps_area.setWidget(self.steps_container)
        form_layout.addWidget(self.steps_area)

        self.error_label = QLabel("")
        self.error_label.setObjectName("offline")
        self.error_label.setWordWrap(True)
        form_layout.addWidget(self.error_label)

        layout.addWidget(self.form_area)

        self.name_edit.textChanged.connect(self._on_form_changed)
        self.target_picker.changed.connect(self._on_form_changed)
        self.repeat_combo.currentIndexChanged.connect(self._on_form_changed)
        self.repeat_spin.valueChanged.connect(self._on_form_changed)
        self.add_color_button.clicked.connect(lambda: self._add_step("color"))
        self.add_bright_button.clicked.connect(lambda: self._add_step("brightness"))
        self.add_blink_button.clicked.connect(lambda: self._add_step("blink"))
        self.add_pause_button.clicked.connect(lambda: self._add_step("pause"))
        self.add_power_button.clicked.connect(lambda: self._add_step("power"))

        self._update_repeat_visibility()
        self._rebuild_summary()
        self._rebuild_timeline()

    # ---------- публичные методы ----------

    def set_slots(self, slots) -> None:
        """Обновляет список лент, сохраняя текущий выбор."""
        self._slots = list(slots)
        self.target_picker.set_slots(self._slots)

    def set_scenario(self, scenario: UserScenario, slots) -> None:
        """Заполняет редактор из сценария; не эмитит changed."""
        self._updating = True
        try:
            self._scenario_id = scenario.id
            self.target_picker.set_slots(list(slots), selected=scenario.targets)
            self.name_edit.setText(scenario.name)

            if scenario.repeat_forever:
                mode = "forever"
            elif scenario.repeat_count > 1:
                mode = "count"
            else:
                mode = "once"
            position = self.repeat_combo.findData(mode)
            self.repeat_combo.setCurrentIndex(position if position >= 0 else 0)
            self.repeat_spin.setValue(max(1, scenario.repeat_count))

            for card in self._cards:
                self.steps_layout.removeWidget(card)
                card.setParent(None)
                card.deleteLater()
            self._cards.clear()

            for step in scenario.steps:
                card = StepCard(step)
                self._connect_card(card)
                self._insert_card_widget(card)

            self._renumber_cards()
            self._update_repeat_visibility()
            self._rebuild_summary()
            self._rebuild_timeline()
            self.error_label.setText("")
            self.reset_progress()
        finally:
            self._updating = False

    def scenario(self) -> UserScenario:
        """Собирает UserScenario из текущего состояния редактора."""
        name = " ".join(self.name_edit.text().split())[:32]
        targets = self.target_picker.selected_targets()
        steps = tuple(card.step() for card in self._cards)
        mode = self.repeat_combo.currentData()
        repeat_forever = mode == "forever"
        repeat_count = self.repeat_spin.value() if mode == "count" else 1
        scenario_id = self._scenario_id or uuid4().hex
        return UserScenario(
            id=scenario_id,
            name=name,
            targets=targets,
            repeat_forever=repeat_forever,
            repeat_count=repeat_count,
            steps=steps,
        )

    def validate(self) -> bool:
        """Проверяет форму; при ошибке пишет в error_label и эмитит сигнал."""
        if not self.name_edit.text().strip():
            return self._fail("Введите название сценария")
        if not self.target_picker.selected_targets():
            return self._fail("Выберите хотя бы одну ленту")
        if len(self._cards) < 1:
            return self._fail("Добавьте хотя бы один шаг")
        self.error_label.setText("")
        return True

    def set_running(self, running: bool) -> None:
        """Блокирует форму и переключает run/stop на время выполнения."""
        self.form_area.setEnabled(not running)
        self.run_button.setEnabled(not running)
        self.preview_button.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def set_progress(
        self, step: int, count: int, elapsed_ms: int, total_ms: int
    ) -> None:
        """Обновляет прогресс-бар и подпись; подсвечивает текущий сегмент."""
        if total_ms > 0:
            shown = min(elapsed_ms, total_ms)
            self.progress_label.setText(
                f"Шаг {step} из {count} · "
                f"{_format_ms(shown)} / {_format_ms(total_ms)}"
            )
            self.progress_bar.setRange(0, total_ms)
            self.progress_bar.setValue(shown)
        else:
            self.progress_label.setText(
                f"Шаг {step} из {count} · {_format_ms(elapsed_ms)}"
            )
            self.progress_bar.setRange(0, 0)

        for index, (segment, base_color) in enumerate(
            zip(self._timeline_segments, self._timeline_colors)
        ):
            if index == step - 1:
                segment.setStyleSheet(
                    f"background: {base_color}; border: 2px solid #ffffff;"
                    " border-radius: 2px;"
                )
            else:
                segment.setStyleSheet(
                    f"background: {base_color}; border: none; border-radius: 2px;"
                )

    def reset_progress(self) -> None:
        """Сбрасывает прогресс и снимает подсветку с сегментов таймлайна."""
        self.progress_label.setText("")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        for segment, base_color in zip(self._timeline_segments, self._timeline_colors):
            segment.setStyleSheet(
                f"background: {base_color}; border: none; border-radius: 2px;"
            )

    # ---------- карточки шагов ----------

    def _insert_card_widget(self, card: StepCard) -> None:
        self._cards.append(card)
        self._relayout_cards()

    def _relayout_cards(self) -> None:
        while self.steps_layout.count():
            self.steps_layout.takeAt(0)
        for card in self._cards:
            self.steps_layout.addWidget(card)
        self.steps_layout.addStretch(1)

    def _renumber_cards(self) -> None:
        count = len(self._cards)
        for index, card in enumerate(self._cards):
            card.set_number(index + 1)
            card.btn_up.setEnabled(count > 1 and index > 0)
            card.btn_down.setEnabled(count > 1 and index < count - 1)

    def _add_step(self, kind: str) -> None:
        if len(self._cards) >= MAX_SCENARIO_STEPS:
            message = "Максимум 32 шага"
            self.error_label.setText(message)
            self.error_occurred.emit(message)
            return
        card = StepCard(_default_step(kind))
        self._connect_card(card)
        self._insert_card_widget(card)
        self._renumber_cards()
        self._rebuild_summary()
        self._rebuild_timeline()
        self._clear_error()
        if not self._updating:
            self.changed.emit()

    def _remove_card(self, card: StepCard) -> None:
        if len(self._cards) <= 1:
            message = "Нужен хотя бы один шаг"
            self.error_label.setText(message)
            self.error_occurred.emit(message)
            return
        self._cards.remove(card)
        card.setParent(None)
        card.deleteLater()
        self._relayout_cards()
        self._renumber_cards()
        self._rebuild_summary()
        self._rebuild_timeline()
        if not self._updating:
            self.changed.emit()

    def _duplicate_card(self, card: StepCard) -> None:
        if len(self._cards) >= MAX_SCENARIO_STEPS:
            message = "Максимум 32 шага"
            self.error_label.setText(message)
            self.error_occurred.emit(message)
            return
        index = self._cards.index(card)
        new_card = StepCard(card.step())
        self._connect_card(new_card)
        self._cards.insert(index + 1, new_card)
        self._relayout_cards()
        self._renumber_cards()
        self._rebuild_summary()
        self._rebuild_timeline()
        if not self._updating:
            self.changed.emit()

    def _move_card(self, card: StepCard, delta: int) -> None:
        index = self._cards.index(card)
        new_index = index + delta
        if new_index < 0 or new_index >= len(self._cards):
            return
        self._cards[index], self._cards[new_index] = (
            self._cards[new_index],
            self._cards[index],
        )
        self._relayout_cards()
        self._renumber_cards()
        self._rebuild_summary()
        self._rebuild_timeline()
        if not self._updating:
            self.changed.emit()

    def _connect_card(self, card: StepCard) -> None:
        card.changed.connect(self._on_step_changed)
        card.up_requested.connect(lambda c=card: self._move_card(c, -1))
        card.down_requested.connect(lambda c=card: self._move_card(c, 1))
        card.duplicate_requested.connect(lambda c=card: self._duplicate_card(c))
        card.remove_requested.connect(lambda c=card: self._remove_card(c))

    # ---------- сигналы и перестройка ----------

    def _on_step_changed(self) -> None:
        if self._updating:
            return
        self._rebuild_summary()
        self._rebuild_timeline()
        self._clear_error()
        self.changed.emit()

    def _on_form_changed(self, *_args) -> None:
        if self._updating:
            return
        self._update_repeat_visibility()
        self._rebuild_summary()
        self._clear_error()
        self.changed.emit()

    def _update_repeat_visibility(self) -> None:
        is_count = self.repeat_combo.currentData() == "count"
        blocker = QSignalBlocker(self.repeat_spin)
        try:
            self.repeat_spin.setVisible(is_count)
            self.repeat_spin.setEnabled(is_count)
        finally:
            del blocker

    def _rebuild_summary(self) -> None:
        steps = len(self._cards)
        per_loop = sum(card.step().duration_sec for card in self._cards)
        mode = self.repeat_combo.currentData()
        if mode == "count":
            count = self.repeat_spin.value()
            total_text = (
                f"{format_seconds(per_loop)} × {count} = "
                f"{format_seconds(per_loop * count)}"
            )
        elif mode == "forever":
            total_text = f"{format_seconds(per_loop)} · бесконечно"
        else:
            total_text = format_seconds(per_loop)
        self.steps_count_label.setText(f"Шагов: {steps}")
        self.summary_label.setText(f"Шагов: {steps} · Всего: {total_text}")

    def _rebuild_timeline(self) -> None:
        while self.timeline_layout.count():
            item = self.timeline_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._timeline_segments.clear()
        self._timeline_colors.clear()

        for index, card in enumerate(self._cards):
            step = card.step()
            duration = max(0.1, step.duration_sec)
            if step.kind in ("color", "blink"):
                color = theme.to_hex(step.rgb)
            elif step.kind == "brightness":
                color = theme.INFO
            elif step.kind == "power":
                color = "#c07030"
            else:
                color = "#555555"
            segment = QFrame()
            segment.setFixedHeight(12)
            segment.setStyleSheet(
                f"background: {color}; border: none; border-radius: 2px;"
            )
            segment.setToolTip(
                f"Шаг {index + 1}: {_kind_title(step.kind)}, "
                f"{format_seconds(step.duration_sec)}"
            )
            self.timeline_layout.addWidget(segment, max(1, int(round(duration * 10))))
            self._timeline_segments.append(segment)
            self._timeline_colors.append(color)

    # ---------- запуск и ошибки ----------

    def _request_run(self, dry_run: bool) -> None:
        if not self.validate():
            return
        self.run_requested.emit(self.scenario(), dry_run)

    def _fail(self, message: str) -> bool:
        self.error_label.setText(message)
        self.error_occurred.emit(message)
        return False

    def _clear_error(self) -> None:
        self.error_label.setText("")


