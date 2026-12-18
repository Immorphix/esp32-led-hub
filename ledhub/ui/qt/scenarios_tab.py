"""Вкладка «Сценарии»: список сценариев, ночной режим, PIR и редактор."""

from __future__ import annotations

from dataclasses import replace
from datetime import time
from uuid import uuid4

from PySide6.QtCore import QSignalBlocker, Qt, Signal

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...config import UserScenario
from ...ui import theme
from .scenario_editor import ScenarioEditor, TargetPicker
from .scenario_wizard import ScenarioWizard


def _parse_time(text: str) -> time | None:
    try:
        return time.fromisoformat(text.strip())
    except ValueError:
        return None


class ScenariosTab(QWidget):
    test_motion_requested = Signal()
    scenario_run_requested = Signal(object, bool)  # (scenario, dry_run)
    scenario_stop_requested = Signal()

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
        self._motion_s2_fade = motion.s2_fade
        self._motion_s2_color = motion.s2_color
        self._night_legacy = False
        self._motion_legacy = False
        self._scenarios: list[UserScenario] = list(app.config.custom_scenarios)
        self._current_key: tuple[str, str] = ("builtin", "night")
        self._dirty = False
        self._running = False
        self._loading = False
        self._build()
        self._load()
        self._reload_list(("builtin", "night"))

    # ---------- построение ----------

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        left.setMinimumWidth(220)
        left.setMaximumWidth(300)
        left_layout = QVBoxLayout(left)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("scenario_list")
        left_layout.addWidget(self.list_widget)

        buttons_row = QHBoxLayout()
        self.new_button = QPushButton("＋ Создать")
        self.new_button.setObjectName("btn_new")
        self.copy_button = QPushButton("Копировать")
        self.copy_button.setObjectName("btn_copy")
        self.delete_button = QPushButton("Удалить")
        self.delete_button.setObjectName("btn_delete")
        buttons_row.addWidget(self.new_button)
        buttons_row.addWidget(self.copy_button)
        buttons_row.addWidget(self.delete_button)
        left_layout.addLayout(buttons_row)
        left_layout.addStretch(1)

        self.stack = QStackedWidget()
        self.stack.setObjectName("scenario_stack")
        self.night_page = self._build_night()
        self.motion_page = self._build_motion()
        self.editor = ScenarioEditor()
        self.stack.addWidget(self.night_page)
        self.stack.addWidget(self.motion_page)
        self.stack.addWidget(self.editor)

        splitter.addWidget(left)
        splitter.addWidget(self.stack)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        row = QHBoxLayout()
        self.save_button = QPushButton("Сохранить настройки")
        self.save_button.setObjectName("btn_save")
        self.save_button.clicked.connect(self._save)
        row.addWidget(self.save_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        self.new_button.clicked.connect(self._create_scenario)
        self.copy_button.clicked.connect(self._copy_scenario)
        self.delete_button.clicked.connect(self._delete_scenario)

        self.editor.changed.connect(self._on_custom_changed)
        self.editor.run_requested.connect(
            lambda scenario, dry_run: self.scenario_run_requested.emit(
                scenario, dry_run
            )
        )
        self.editor.stop_requested.connect(self.scenario_stop_requested.emit)
        self.editor.error_occurred.connect(self.log)

    def _build_night(self) -> QGroupBox:
        box = QGroupBox("Ночной режим")
        layout = QVBoxLayout(box)

        self.night_enabled = QCheckBox("Включить ночной режим")
        layout.addWidget(self.night_enabled)

        time_row = QHBoxLayout()
        time_row.addWidget(QLabel("Работает с:"))
        self.night_start = QLineEdit()
        self.night_start.setMaximumWidth(80)
        time_row.addWidget(self.night_start)
        time_row.addWidget(QLabel("до:"))
        self.night_end = QLineEdit()
        self.night_end.setMaximumWidth(80)
        time_row.addWidget(self.night_end)
        time_row.addStretch(1)
        layout.addLayout(time_row)

        self.night_legacy_label = QLabel("")
        self.night_legacy_label.setObjectName("muted")
        self.night_legacy_label.setWordWrap(True)
        self.night_legacy_label.setVisible(False)
        layout.addWidget(self.night_legacy_label)

        picker_row = QHBoxLayout()
        picker_row.addWidget(QLabel("Применять к лентам:"))
        self.night_picker = TargetPicker()
        self.night_picker.setObjectName("night_picker")
        picker_row.addWidget(self.night_picker, 1)
        layout.addLayout(picker_row)

        params_row = QHBoxLayout()
        params_row.addWidget(QLabel("Цвет:"))
        self.night_color_button = QPushButton()
        self.night_color_button.clicked.connect(
            lambda: self._pick_color(self._night_color, self._set_night_color)
        )
        params_row.addWidget(self.night_color_button)
        params_row.addWidget(QLabel("Яркость (%):"))
        self.night_bright = QSpinBox()
        self.night_bright.setRange(1, 100)
        params_row.addWidget(self.night_bright)
        params_row.addStretch(1)
        layout.addLayout(params_row)

        self.night_picker.changed.connect(self._on_night_picker_changed)
        return box

    def _build_motion(self) -> QGroupBox:
        box = QGroupBox("Датчик движения (PIR)")
        layout = QVBoxLayout(box)

        self.motion_enabled = QCheckBox("Включить сценарий движения")
        layout.addWidget(self.motion_enabled)

        time_row = QHBoxLayout()
        time_row.addWidget(QLabel("Общее время (сек):"))
        self.motion_time = QSpinBox()
        self.motion_time.setRange(5, 300)
        time_row.addWidget(self.motion_time)
        time_row.addStretch(1)
        layout.addLayout(time_row)

        self.motion_legacy_label = QLabel("")
        self.motion_legacy_label.setObjectName("muted")
        self.motion_legacy_label.setWordWrap(True)
        self.motion_legacy_label.setVisible(False)
        layout.addWidget(self.motion_legacy_label)

        picker_row = QHBoxLayout()
        picker_row.addWidget(QLabel("Применять к лентам:"))
        self.motion_picker = TargetPicker()
        self.motion_picker.setObjectName("motion_picker")
        picker_row.addWidget(self.motion_picker, 1)
        layout.addLayout(picker_row)

        params_row = QHBoxLayout()
        params_row.addWidget(QLabel("Затухание до цвета (сек):"))
        self.s1_fade = QSpinBox()
        self.s1_fade.setRange(1, 60)
        params_row.addWidget(self.s1_fade)
        params_row.addWidget(QLabel("Цвет:"))
        self.s1_color_button = QPushButton()
        self.s1_color_button.clicked.connect(
            lambda: self._pick_color(self._s1_color, self._set_s1_color)
        )
        params_row.addWidget(self.s1_color_button)
        params_row.addStretch(1)
        layout.addLayout(params_row)

        hint = QLabel(
            "PIR на текущем стенде не подключён: настройки сохраняются; "
            "кнопка ниже проигрывает сценарий вручную."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.test_motion = QPushButton("Тест движения")
        self.test_motion.clicked.connect(lambda: self.test_motion_requested.emit())
        layout.addWidget(self.test_motion)

        self.motion_picker.changed.connect(self._on_motion_picker_changed)
        return box

    # ---------- список сценариев ----------

    def _custom_item_text(self, sc: UserScenario) -> str:
        text = f"{sc.name} · {len(sc.steps)} шаг(ов)"
        if self._current_key == ("custom", sc.id) and self._dirty:
            return "• " + text
        return text

    def _refresh_item_texts(self) -> None:
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            if item is None:
                continue
            key = item.data(Qt.ItemDataRole.UserRole)
            if not isinstance(key, tuple) or key[0] != "custom":
                continue
            sc = next((s for s in self._scenarios if s.id == key[1]), None)
            if sc is None:
                continue
            item.setText(self._custom_item_text(sc))

    def _find_row(self, key: tuple[str, str]) -> int:
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == key:
                return row
        return -1

    def _reload_list(self, select_key: tuple[str, str] | None = None) -> None:
        self._loading = True
        try:
            blocker = QSignalBlocker(self.list_widget)
            try:
                self.list_widget.clear()
                night_item = QListWidgetItem("Ночной режим · встроенный")
                night_item.setData(Qt.ItemDataRole.UserRole, ("builtin", "night"))
                self.list_widget.addItem(night_item)
                motion_item = QListWidgetItem("Датчик движения (PIR) · встроенный")
                motion_item.setData(Qt.ItemDataRole.UserRole, ("builtin", "motion"))
                self.list_widget.addItem(motion_item)
                for sc in self._scenarios:
                    item = QListWidgetItem(self._custom_item_text(sc))
                    item.setData(Qt.ItemDataRole.UserRole, ("custom", sc.id))
                    self.list_widget.addItem(item)

                key = select_key if select_key is not None else self._current_key
                row = self._find_row(key)
                if row < 0:
                    key = ("builtin", "night")
                    row = 0
                self.list_widget.setCurrentRow(row)
                self._current_key = key
            finally:
                del blocker
        finally:
            self._loading = False
        self._show_key(self._current_key)

    def _on_row_changed(self, row: int) -> None:
        if self._loading or row < 0:
            return
        item = self.list_widget.item(row)
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key == self._current_key:
            return
        self._switch_to(key)

    def _switch_to(self, key: tuple[str, str]) -> None:
        if self._current_key[0] == "custom" and self._dirty:
            if not self._confirm_discard():
                self._restore_list_selection()
                return
        self._show_key(key)

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Несохранённые изменения",
            "Изменения сценария не сохранены. Продолжить без сохранения?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _restore_list_selection(self) -> None:
        blocker = QSignalBlocker(self.list_widget)
        try:
            row = self._find_row(self._current_key)
            if row >= 0:
                self.list_widget.setCurrentRow(row)
        finally:
            del blocker

    def _show_key(self, key: tuple[str, str]) -> None:
        self._current_key = key
        kind, ident = key
        if kind == "builtin":
            self.stack.setCurrentIndex(0 if ident == "night" else 1)
            self._dirty = False
        else:
            sc = next((s for s in self._scenarios if s.id == ident), None)
            if sc is not None:
                self.editor.set_scenario(sc, self.app.slots)
                self.stack.setCurrentIndex(2)
                self._dirty = False
        self._update_buttons()
        self._refresh_item_texts()

    def _update_buttons(self) -> None:
        custom_selected = self._current_key[0] == "custom"
        enabled = not self._running
        self.list_widget.setEnabled(enabled)
        self.new_button.setEnabled(enabled)
        self.copy_button.setEnabled(enabled and custom_selected)
        self.delete_button.setEnabled(enabled and custom_selected)
        self.save_button.setEnabled(enabled)

    def _on_custom_changed(self) -> None:
        if self._loading:
            return
        self._dirty = True
        sc = self.editor.scenario()
        row = self._find_row(("custom", sc.id))
        if row >= 0:
            item = self.list_widget.item(row)
            if item is not None:
                item.setText(self._custom_item_text(sc))

    # ---------- структурные операции ----------

    def _commit_list(self) -> None:
        self.app.config = replace(
            self.app.config, custom_scenarios=list(self._scenarios)
        )
        self.on_change()

    def _add_user_scenario(self, scenario: UserScenario) -> None:
        self._scenarios.append(scenario)
        self._dirty = False
        self._commit_list()
        self._reload_list(("custom", scenario.id))

    def _create_scenario(self) -> None:
        if self._running:
            return
        if self._dirty and not self._confirm_discard():
            return
        default_name = f"Мой сценарий {len(self._scenarios)+1}"[:32]
        dlg = ScenarioWizard(self.app.slots, default_name, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        sc = dlg.scenario()
        if sc is not None:
            self._add_user_scenario(sc)
            self.log(f"Создан сценарий: {sc.name}")

    def _copy_scenario(self) -> None:
        if self._running:
            return
        if self._current_key[0] != "custom":
            return
        if self._dirty and not self._confirm_discard():
            return
        base = next(
            (s for s in self._scenarios if s.id == self._current_key[1]), None
        )
        if base is None:
            return
        suffix = " (копия)"
        stem = (base.name or "Сценарий")[: 32 - len(suffix)].rstrip()
        copy_name = (stem or "Сценарий") + suffix
        copy = replace(base, id=uuid4().hex, name=copy_name[:32])
        self._add_user_scenario(copy)
        self.log(f"Сценарий скопирован: {copy.name}")

    def _delete_scenario(self) -> None:
        if self._running:
            return
        if self._current_key[0] != "custom":
            return
        sc = next(
            (s for s in self._scenarios if s.id == self._current_key[1]), None
        )
        if sc is None:
            return
        if not self._confirm_delete(sc.name):
            return
        self._scenarios.remove(sc)
        self._dirty = False
        self._commit_list()
        self._reload_list(("builtin", "night"))
        self.log(f"Сценарий удалён: {sc.name}")

    def _confirm_delete(self, name: str) -> bool:
        answer = QMessageBox.question(
            self,
            "Удалить сценарий",
            f"Удалить «{name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ---------- сохранение и загрузка ----------

    def _save(self) -> bool:
        if self._running:
            return False
        if self._current_key[0] == "builtin":
            start = _parse_time(self.night_start.text())
            end = _parse_time(self.night_end.text())
            if start is None or end is None:
                self.log("Ночной режим: время должно быть в формате ЧЧ:ММ")
                return False
            scenarios = self.app.config.scenarios
            if self._night_legacy:
                night_targets: tuple[str, ...] = ()
            else:
                night_targets = self.night_picker.selected_targets()
                if not night_targets:
                    self.log("Ночной режим: выберите хотя бы одну ленту")
                    return False
            if self._motion_legacy:
                motion_targets: tuple[str, ...] = ()
            else:
                motion_targets = self.motion_picker.selected_targets()
                if not motion_targets:
                    self.log("PIR: выберите хотя бы одну ленту")
                    return False
            night = replace(
                scenarios.night,
                enabled=self.night_enabled.isChecked(),
                start=start.strftime("%H:%M"),
                end=end.strftime("%H:%M"),
                target=int(scenarios.night.target),
                color=self._night_color,
                bright=self.night_bright.value(),
                targets=night_targets,
            )
            motion_s1_fade = self.s1_fade.value()
            motion_s1_color = self._s1_color
            if self._motion_legacy and scenarios.motion.target == 2:
                motion_s2_fade = motion_s1_fade
                motion_s2_color = motion_s1_color
            else:
                motion_s2_fade = self._motion_s2_fade
                motion_s2_color = self._motion_s2_color
            motion = replace(
                scenarios.motion,
                enabled=self.motion_enabled.isChecked(),
                total_time=self.motion_time.value(),
                target=int(scenarios.motion.target),
                s1_fade=motion_s1_fade,
                s1_color=motion_s1_color,
                s2_fade=motion_s2_fade,
                s2_color=motion_s2_color,
                targets=motion_targets,
            )
            self._motion_s2_fade = motion_s2_fade
            self._motion_s2_color = motion_s2_color
            self._s2_color = motion_s2_color
            self.app.config = replace(
                self.app.config, scenarios=replace(scenarios, night=night, motion=motion)
            )
            self.on_change()
            self.log("Сценарии сохранены")
            return True

        if not self.editor.validate():
            return False
        sc = self.editor.scenario()
        for index, existing in enumerate(self._scenarios):
            if existing.id == sc.id:
                self._scenarios[index] = sc
                break
        else:
            self._scenarios.append(sc)
        self._dirty = False
        self.app.config = replace(
            self.app.config, custom_scenarios=list(self._scenarios)
        )
        self.on_change()
        self._refresh_item_texts()
        self.log(f"Сценарий сохранён: {sc.name}")
        return True

    @staticmethod
    def _legacy_night_text(target: int) -> str:
        if target == 0:
            where = "обе ленты (узлы 1 и 2)"
        elif target == 2:
            where = "узел 2"
        else:
            where = "узел 1"
        return (
            f"Сейчас используется старая адресация: {where}. "
            "Выберите реальные ленты ниже и сохраните настройки."
        )

    @staticmethod
    def _legacy_motion_text(target: int) -> str:
        if target == 0:
            where = "обе старые ленты (слоты 1 и 2)"
        elif target == 2:
            where = "старая лента 2 (слот 2)"
        else:
            where = "старая лента 1 (слот 1)"
        return (
            f"Сейчас используется старая адресация: {where}. "
            "Выберите реальные ленты ниже и сохраните настройки."
        )

    def _on_night_picker_changed(self) -> None:
        if self._loading:
            return
        self._night_legacy = False
        self.night_legacy_label.setVisible(False)

    def _on_motion_picker_changed(self) -> None:
        if self._loading:
            return
        self._motion_legacy = False
        self.motion_legacy_label.setVisible(False)

    def _load(self) -> None:
        self._loading = True
        try:
            night = self.app.config.scenarios.night
            motion = self.app.config.scenarios.motion
            self.night_enabled.setChecked(night.enabled)
            self.night_start.setText(night.start)
            self.night_end.setText(night.end)
            self.night_bright.setValue(night.bright)
            self._set_night_color(night.color, save=False)
            self._night_legacy = not bool(night.targets)
            self.night_picker.set_slots(
                self.app.slots,
                selected=night.targets if night.targets else ("all",),
            )
            if self._night_legacy:
                self.night_picker.clear_selection()
                self.night_legacy_label.setText(self._legacy_night_text(night.target))
            else:
                self.night_picker.set_targets(night.targets)
            self.night_legacy_label.setVisible(self._night_legacy)

            self.motion_enabled.setChecked(motion.enabled)
            self.motion_time.setValue(motion.total_time)
            self._motion_s2_fade = motion.s2_fade
            self._motion_s2_color = motion.s2_color
            self._s2_color = motion.s2_color
            self._motion_legacy = not bool(motion.targets)
            self.motion_picker.set_slots(
                self.app.slots,
                selected=motion.targets if motion.targets else ("all",),
            )
            if self._motion_legacy:
                self.motion_picker.clear_selection()
                self.motion_legacy_label.setText(self._legacy_motion_text(motion.target))
                effective_fade, effective_color = (
                    (motion.s2_fade, motion.s2_color)
                    if motion.target == 2
                    else (motion.s1_fade, motion.s1_color)
                )
            else:
                self.motion_picker.set_targets(motion.targets)
                effective_fade, effective_color = motion.s1_fade, motion.s1_color
            self.s1_fade.setValue(effective_fade)
            self._set_s1_color(effective_color, save=False)
            self.motion_legacy_label.setVisible(self._motion_legacy)
        finally:
            self._loading = False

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
        button = getattr(self, "s2_color_button", None)
        if button is not None:
            self._style_color_button(button, rgb)
        if save:
            self._save()

    # ---------- служебные методы ----------

    def refresh_slots(self) -> None:
        self.editor.set_slots(self.app.slots)
        self._refresh_builtin_picker(self.night_picker, self._night_legacy)
        self._refresh_builtin_picker(self.motion_picker, self._motion_legacy)

    def _refresh_builtin_picker(self, picker: TargetPicker, legacy: bool) -> None:
        selected = () if legacy else picker.selected_targets()
        picker.set_slots(self.app.slots, selected=selected if selected else ("all",))
        if legacy or not selected:
            picker.clear_selection()

    def set_scenario_running(self, running: bool) -> None:
        self._running = running
        self.editor.set_running(running)
        if running:
            self.editor.reset_progress()
        self._update_buttons()

    def update_progress(self, step: int, count: int, elapsed_ms: int, total_ms: int) -> None:
        self.editor.set_progress(step, count, elapsed_ms, total_ms)

    def set_error(self, message: str) -> None:
        self.editor.error_label.setText(message)

    def has_unsaved_changes(self) -> bool:
        return self._dirty