"""Мастер создания кастомного сценария: название, ленты, длительность и повтор.

Чистый Qt-слой без знания о приложении: собирает UserScenario из формы.
Подключение к вкладке «Сценарии» — позже.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ...config import MAX_SCENARIO_STEPS, ScenarioStep, UserScenario
from .scenario_editor import TargetPicker


class ScenarioWizard(QDialog):
    """Диалог мастера: одна форма -> один UserScenario."""

    def __init__(self, slots, default_name: str = "Мой сценарий", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Новый сценарий")
        self.setModal(True)
        self.setMinimumWidth(420)
        self._result: UserScenario | None = None

        # Название.
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("wizard_name")
        self.name_edit.setMaxLength(32)
        self.name_edit.setText(default_name[:32] if default_name else "Мой сценарий")

        # Ленты.
        self.target_picker = TargetPicker()
        self.target_picker.setObjectName("wizard_targets")
        self.target_picker.set_slots(list(slots))
        self.target_picker.set_targets(("all",))

        # Длительность и количество шагов.
        self.total_spin = QDoubleSpinBox()
        self.total_spin.setObjectName("wizard_total")
        self.total_spin.setRange(0.1, 3600.0)
        self.total_spin.setDecimals(1)
        self.total_spin.setSingleStep(0.1)
        self.total_spin.setSuffix(" с")
        self.total_spin.setValue(10.0)

        self.steps_spin = QSpinBox()
        self.steps_spin.setObjectName("wizard_steps")
        self.steps_spin.setRange(1, MAX_SCENARIO_STEPS)
        self.steps_spin.setValue(3)

        # Повтор.
        self.repeat_combo = QComboBox()
        self.repeat_combo.addItem("Один раз", "once")
        self.repeat_combo.addItem("Повторить N раз", "count")
        self.repeat_combo.addItem("Бесконечно", "forever")

        self.repeat_spin = QSpinBox()
        self.repeat_spin.setRange(1, 999)
        self.repeat_spin.setValue(2)

        # Ошибки и кнопки.
        self.error_label = QLabel("")
        self.error_label.setObjectName("offline")
        self.error_label.setWordWrap(True)

        self.btn_create = QPushButton("Создать")
        self.btn_create.setObjectName("wizard_create")
        self.btn_cancel = QPushButton("Отмена")
        self.btn_cancel.setObjectName("wizard_cancel")

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.addRow("Название:", self.name_edit)
        form.addRow(QLabel("Ленты"), self.target_picker)
        form.addRow("Общая длительность, с", self.total_spin)
        form.addRow("Количество шагов", self.steps_spin)

        repeat_row = QHBoxLayout()
        repeat_row.addWidget(self.repeat_combo)
        repeat_row.addWidget(self.repeat_spin)
        repeat_row.addStretch(1)
        form.addRow("Повтор", repeat_row)
        layout.addLayout(form)

        layout.addWidget(self.error_label)

        buttons_row = QHBoxLayout()
        buttons_row.addStretch(1)
        buttons_row.addWidget(self.btn_cancel)
        buttons_row.addWidget(self.btn_create)
        layout.addLayout(buttons_row)

        self.steps_spin.valueChanged.connect(self._on_steps_changed)
        self.repeat_combo.currentIndexChanged.connect(self._update_repeat_visibility)
        self.target_picker.changed.connect(self._clear_error)
        self.name_edit.textChanged.connect(self._clear_error)
        self.btn_create.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)

        self._update_repeat_visibility()
        self._on_steps_changed()

    # ---------- сборка сценария ----------

    def build_scenario(self) -> UserScenario:
        """Собирает UserScenario из текущих значений формы."""
        name = " ".join(self.name_edit.text().split())[:32]
        if not name:
            name = "Мой сценарий"
        targets = self.target_picker.selected_targets()
        if not targets:
            targets = ("all",)

        total = round(float(self.total_spin.value()), 1)
        count = int(self.steps_spin.value())
        base = round(total / count, 1)
        if count == 1:
            durations = [total]
        else:
            durations = [max(0.1, base)] * (count - 1)
            durations.append(max(0.1, round(total - base * (count - 1), 1)))

        steps = tuple(
            ScenarioStep(
                kind="color",
                rgb=(255, 190, 110),
                bright=100,
                duration_sec=duration,
                transition_sec=0.0,
            )
            for duration in durations
        )

        mode = self.repeat_combo.currentData()
        repeat_forever = mode == "forever"
        repeat_count = self.repeat_spin.value() if mode == "count" else 1
        return UserScenario(
            name=name,
            targets=targets,
            repeat_forever=repeat_forever,
            repeat_count=repeat_count,
            steps=steps,
        )

    def scenario(self) -> UserScenario | None:
        """Готовый сценарий или None, если диалог не принят."""
        return self._result

    # ---------- accept/reject ----------

    def accept(self) -> None:
        if not self.name_edit.text().strip():
            self.error_label.setText("Введите название сценария")
            return
        if not self.target_picker.selected_targets():
            self.error_label.setText("Выберите хотя бы одну ленту")
            return
        self.error_label.setText("")
        self._result = self.build_scenario()
        super().accept()

    # ---------- сигналы ----------

    def _on_steps_changed(self, *_args) -> None:
        min_total = round(self.steps_spin.value() * 0.1, 1)
        self.total_spin.setMinimum(min_total)

    def _update_repeat_visibility(self, *_args) -> None:
        is_count = self.repeat_combo.currentData() == "count"
        self.repeat_spin.setVisible(is_count)
        self.repeat_spin.setEnabled(is_count)

    def _clear_error(self) -> None:
        self.error_label.setText("")
