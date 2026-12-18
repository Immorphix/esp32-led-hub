"""Offscreen-тесты вкладки «Сценарии» и её связки с MainWindow.

Создаются реальные LedHubApp/ScenariosTab/MainWindow с временным конфигом,
без запуска serial-порта. Модальные подтверждения подменяются monkeypatch.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from ledhub.app import LedHubApp
from ledhub.config import (
    AppConfig,
    MotionScene,
    NightScene,
    Scenarios,
    ScenarioStep,
    UserScenario,
)
from ledhub.ui.qt import devices_tab as devices_tab_module
from ledhub.ui.qt.main_window import MainWindow
from ledhub.ui.qt.scenario_editor import ScenarioEditor, StepCard
from ledhub.ui.qt.scenarios_tab import ScenariosTab

MAC1 = "aa:bb:cc:dd:ee:01"
MAC2 = "aa:bb:cc:dd:ee:02"
MAC3 = "aa:bb:cc:dd:ee:03"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


# ---------- вспомогательные данные ----------


class FakeSender:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True


def strip_payload(
    strip_id: int,
    mac: str,
    *,
    power: bool = False,
    bright: int = 0,
    rgb: tuple[int, int, int] = (0, 0, 0),
    ble: bool = True,
) -> dict:
    return {
        "id": strip_id,
        "ble": ble,
        "bleMac": mac,
        "power": power,
        "bright": bright,
        "r": rgb[0],
        "g": rgb[1],
        "b": rgb[2],
    }


def node_payload(node_id: int, strips: list[dict], *, online: bool = True) -> dict:
    return {"id": node_id, "online": online, "strips": strips}


def default_nodes() -> list[dict]:
    return [
        node_payload(
            1,
            [
                strip_payload(1, MAC1),
                strip_payload(2, MAC2),
            ],
        )
    ]


def four_strip_nodes() -> list[dict]:
    return [
        node_payload(
            1,
            [strip_payload(index, f"aa:bb:cc:dd:ee:0{index}") for index in range(1, 5)],
        )
    ]


def make_app(nodes: list[dict] | None = None) -> tuple[LedHubApp, FakeSender]:
    sender = FakeSender()
    app = LedHubApp(sender, AppConfig())
    if nodes is not None:
        app.update_nodes(nodes)
    return app, sender


def make_tab(
    app: LedHubApp | None = None,
) -> tuple[ScenariosTab, LedHubApp, list[bool], list[str]]:
    if app is None:
        app, _ = make_app(default_nodes())
    changes: list[bool] = []
    logs: list[str] = []
    tab = ScenariosTab(app, lambda: changes.append(True), logs.append)
    return tab, app, changes, logs


def make_scenario(
    scenario_id: str = "scn-1",
    name: str = "Вечер",
    *,
    targets: tuple[str, ...] = ("all",),
    steps: tuple[ScenarioStep, ...] | None = None,
    repeat_forever: bool = False,
    repeat_count: int = 1,
) -> UserScenario:
    if steps is None:
        steps = (
            ScenarioStep(
                kind="color",
                rgb=(10, 20, 30),
                bright=80,
                duration_sec=1.0,
                transition_sec=0.0,
            ),
        )
    return UserScenario(
        id=scenario_id,
        name=name,
        targets=tuple(targets),
        repeat_forever=repeat_forever,
        repeat_count=repeat_count,
        steps=tuple(steps),
    )


# ---------- 1. Базовая вкладка и встроенные сценарии ----------


def test_scenarios_tab_builtin_list_switch_and_motion_signal(qapp):
    app, _ = make_app()  # пустой конфиг, слотов нет
    changes: list[bool] = []
    logs: list[str] = []
    tab = ScenariosTab(app, lambda: changes.append(True), logs.append)

    assert tab.list_widget.count() == 2
    assert "Ночной режим" in tab.list_widget.item(0).text()
    assert "PIR" in tab.list_widget.item(1).text()
    assert tab.list_widget.currentRow() == 0
    assert tab._current_key == ("builtin", "night")
    assert tab.stack.currentIndex() == 0

    motion_events: list[bool] = []
    tab.test_motion_requested.connect(lambda: motion_events.append(True))
    tab.test_motion.click()
    assert motion_events == [True]

    # Выбор PIR переключает stack на страницу motion.
    tab.list_widget.setCurrentRow(1)
    assert tab._current_key == ("builtin", "motion")
    assert tab.stack.currentIndex() == 1
    tab.test_motion.click()
    assert motion_events == [True, True]

    # Формы загружены из app.config.scenarios (значения по умолчанию).
    night = app.config.scenarios.night
    motion = app.config.scenarios.motion
    assert tab.night_enabled.isChecked() is night.enabled
    assert tab.night_start.text() == night.start
    assert tab.night_end.text() == night.end
    assert tab.night_picker.selected_targets() == ()
    assert tab._night_legacy is True
    assert tab.night_bright.value() == night.bright
    assert tab._night_color == night.color

    assert tab.motion_enabled.isChecked() is motion.enabled
    assert tab.motion_time.value() == motion.total_time
    assert tab.motion_picker.selected_targets() == ()
    assert tab._motion_legacy is True
    assert tab.s1_fade.value() == motion.s1_fade
    assert tab._motion_s2_fade == motion.s2_fade
    assert tab._s1_color == motion.s1_color
    assert tab._motion_s2_color == motion.s2_color
    assert changes == []
    assert logs == []


def test_scenarios_tab_loads_custom_night_and_motion_from_config(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            night=NightScene(
                enabled=False,
                start="22:15",
                end="06:45",
                target=2,
                color=(1, 2, 3),
                bright=42,
            ),
            motion=MotionScene(
                enabled=False,
                total_time=25,
                target=2,
                s1_fade=7,
                s1_color=(4, 5, 6),
                s2_fade=9,
                s2_color=(7, 8, 9),
            ),
        )
    )
    app = LedHubApp(FakeSender(), config)
    tab = ScenariosTab(app, lambda: None, lambda _message: None)

    assert tab.night_enabled.isChecked() is False
    assert tab.night_start.text() == "22:15"
    assert tab.night_end.text() == "06:45"
    assert tab.night_picker.selected_targets() == ()
    assert tab._night_legacy is True
    assert "старая адресация" in tab.night_legacy_label.text()
    assert "узел 2" in tab.night_legacy_label.text()
    assert tab.night_bright.value() == 42
    assert tab._night_color == (1, 2, 3)

    assert tab.motion_enabled.isChecked() is False
    assert tab.motion_time.value() == 25
    assert tab.motion_picker.selected_targets() == ()
    assert tab._motion_legacy is True
    assert "старая адресация" in tab.motion_legacy_label.text()
    assert "лента 2" in tab.motion_legacy_label.text()
    # В легаси target=2 общий профиль UI показывает эффективные s2-значения.
    assert tab.s1_fade.value() == 9
    assert tab._s1_color == (7, 8, 9)
    assert tab._motion_s2_fade == 9
    assert tab._motion_s2_color == (7, 8, 9)


# ---------- 2. Добавление пользовательского сценария ----------


def test_add_user_scenario_selects_loads_and_syncs_config(qapp):
    tab, app, changes, logs = make_tab(make_app(default_nodes())[0])
    scenario = make_scenario(
        "scn-add",
        "Добавленный",
        targets=(f"mac:{MAC1}",),
        steps=(
            ScenarioStep(
                kind="color",
                rgb=(1, 2, 3),
                bright=50,
                duration_sec=2.0,
                transition_sec=0.0,
            ),
            ScenarioStep(kind="pause", duration_sec=1.0, transition_sec=0.0),
        ),
    )

    tab._add_user_scenario(scenario)

    assert tab.list_widget.count() == 3
    item = tab.list_widget.item(2)
    assert item.data(Qt.ItemDataRole.UserRole) == ("custom", scenario.id)
    assert item.text() == "Добавленный · 2 шаг(ов)"
    assert tab.list_widget.currentRow() == 2
    assert tab._current_key == ("custom", scenario.id)
    assert tab.stack.currentIndex() == 2

    assert tab.editor.name_edit.text() == "Добавленный"
    assert tab.editor.target_picker.selected_targets() == (f"mac:{MAC1}",)
    assert len(tab.editor._cards) == 2
    assert [card.step() for card in tab.editor._cards] == list(scenario.steps)
    assert tab.editor.scenario() == scenario

    assert app.config.custom_scenarios == [scenario]
    assert changes == [True]
    assert logs == []
    assert tab._dirty is False


# ---------- 3. Редактирование и сохранение ----------


def test_edit_save_updates_list_config_and_dirty_state(qapp):
    tab, app, changes, logs = make_tab()
    scenario = make_scenario("scn-edit", "Вечер")
    tab._add_user_scenario(scenario)
    assert changes == [True]

    # Меняем имя.
    tab.editor.name_edit.setText("Новый вечер")
    assert tab._dirty is True
    assert tab.list_widget.item(2).text() == "• Новый вечер · 1 шаг(ов)"
    assert changes == [True]  # on_change только при сохранении

    # Меняем шаг.
    tab.editor._cards[0].duration_spin.setValue(3.0)
    assert tab._dirty is True
    assert tab.list_widget.item(2).text().startswith("• ")

    assert tab._save() is True
    saved = app.config.custom_scenarios[0]
    assert saved.id == "scn-edit"
    assert saved.name == "Новый вечер"
    assert saved.steps[0].duration_sec == 3.0
    assert tab._dirty is False
    assert tab.list_widget.item(2).text() == "Новый вечер · 1 шаг(ов)"
    assert not tab.list_widget.item(2).text().startswith("• ")
    assert changes == [True, True]
    assert "Новый вечер" in logs[-1]

    # Пустое имя: validate()/ _save() -> False, конфиг не меняется.
    config_before = app.config
    scenarios_before = list(app.config.custom_scenarios)
    tab.editor.name_edit.setText("")
    assert tab._dirty is True
    assert tab.editor.validate() is False
    assert tab.editor.error_label.text() != ""
    assert tab._save() is False
    assert app.config is config_before
    assert app.config.custom_scenarios == scenarios_before
    assert tab._dirty is True
    assert changes == [True, True]
    assert logs[-1] == tab.editor.error_label.text()


# ---------- 4. Копирование и удаление ----------


def test_copy_scenario_creates_selected_copy_with_new_id(qapp):
    tab, app, changes, logs = make_tab()
    base = make_scenario("base-copy", "Вечер")
    tab._add_user_scenario(base)
    changes.clear()
    logs.clear()

    tab._copy_scenario()

    assert len(app.config.custom_scenarios) == 2
    saved_base, copy = app.config.custom_scenarios
    assert saved_base == base
    assert copy.id != base.id
    assert copy.name == "Вечер (копия)"
    assert "(копия)" in copy.name
    assert len(copy.name) <= 32
    assert copy.steps == base.steps
    assert copy.targets == base.targets
    assert tab._current_key == ("custom", copy.id)
    assert tab.list_widget.count() == 4
    assert tab.stack.currentIndex() == 2
    assert tab.editor.name_edit.text() == copy.name
    assert tab._dirty is False
    assert changes == [True]
    assert any("скопирован" in line.lower() for line in logs)


def test_regression_copy_long_name_keeps_full_copy_suffix(qapp):
    tab, app, _changes, _logs = make_tab()
    base = make_scenario("base-long", "Очень длинное название сценария 12345")
    assert len(base.name) >= 30
    tab._add_user_scenario(base)

    tab._copy_scenario()

    copy = app.config.custom_scenarios[-1]
    assert copy.id != base.id
    assert copy.name != base.name
    assert len(copy.name) <= 32
    assert copy.name.endswith(" (копия)")
    assert "(копия)" in copy.name


def test_regression_copy_short_name_keeps_exact_form(qapp):
    tab, app, _changes, _logs = make_tab()
    base = make_scenario("base-short", "Имя")
    tab._add_user_scenario(base)

    tab._copy_scenario()

    copy = app.config.custom_scenarios[-1]
    assert copy.id != base.id
    assert copy.name == "Имя (копия)"
    assert len(copy.name) <= 32


def test_delete_scenario_confirmation_true_and_false(qapp):
    tab, app, changes, logs = make_tab()
    base = make_scenario("base-del", "Базовый")
    tab._add_user_scenario(base)
    tab._copy_scenario()
    copy = app.config.custom_scenarios[-1]
    assert tab._current_key == ("custom", copy.id)

    # Подтверждение: удаляем копию и переходим на встроенный ночной режим.
    delete_calls: list[str] = []
    tab._confirm_delete = lambda name: delete_calls.append(name) or True
    changes.clear()
    logs.clear()
    tab._delete_scenario()

    assert delete_calls == [copy.name]
    assert len(app.config.custom_scenarios) == 1
    assert app.config.custom_scenarios[0].id == base.id
    assert len(tab._scenarios) == 1
    assert tab._current_key == ("builtin", "night")
    assert tab.list_widget.currentRow() == 0
    assert tab.list_widget.count() == 3
    assert tab.stack.currentIndex() == 0
    assert tab._dirty is False
    assert changes == [True]
    assert logs and copy.name in logs[-1]

    # Отказ: ничего не удаляется.
    row = tab._find_row(("custom", base.id))
    assert row == 2
    tab.list_widget.setCurrentRow(row)
    assert tab._current_key == ("custom", base.id)
    assert tab.stack.currentIndex() == 2

    config_before = app.config
    changes.clear()
    logs.clear()
    declined_calls: list[str] = []
    tab._confirm_delete = lambda name: declined_calls.append(name) or False
    tab._delete_scenario()

    assert declined_calls == [base.name]
    assert app.config is config_before
    assert app.config.custom_scenarios == [base]
    assert len(tab._scenarios) == 1
    assert tab._current_key == ("custom", base.id)
    assert tab.list_widget.currentRow() == row
    assert tab.list_widget.count() == 3
    assert tab.stack.currentIndex() == 2
    assert changes == []
    assert logs == []


# ---------- 5. Переключение с dirty-сценария ----------


def test_switching_dirty_custom_respects_confirm_discard(qapp):
    tab, app, changes, _logs = make_tab()
    base = make_scenario("base-dirty", "Вечер")
    tab._add_user_scenario(base)
    custom_row = tab.list_widget.currentRow()
    assert custom_row == 2

    tab.editor.name_edit.setText("Черновик")
    assert tab._dirty is True
    assert tab.list_widget.item(custom_row).text() == "• Черновик · 1 шаг(ов)"

    # Отказ от переключения: выделение возвращается на custom, изменения целы.
    tab._confirm_discard = lambda: False
    tab.list_widget.setCurrentRow(1)  # PIR
    assert tab._current_key == ("custom", base.id)
    assert tab.stack.currentIndex() == 2
    assert tab.list_widget.currentRow() == custom_row
    assert tab._dirty is True
    assert tab.editor.name_edit.text() == "Черновик"
    assert app.config.custom_scenarios == [base]
    assert tab.list_widget.item(custom_row).text() == "• Черновик · 1 шаг(ов)"

    # Согласие: переключаемся на builtin, dirty сбрасывается.
    tab._confirm_discard = lambda: True
    tab.list_widget.setCurrentRow(0)  # Ночной режим
    assert tab._current_key == ("builtin", "night")
    assert tab.stack.currentIndex() == 0
    assert tab.list_widget.currentRow() == 0
    assert tab._dirty is False

    # Возврат к custom загружает сохранённое имя, черновик отброшен.
    tab.list_widget.setCurrentRow(custom_row)
    assert tab._current_key == ("custom", base.id)
    assert tab.stack.currentIndex() == 2
    assert tab.editor.name_edit.text() == "Вечер"
    assert app.config.custom_scenarios == [base]
    assert changes == [True]  # on_change не вызывался


# ---------- Регрессии маркера "• " dirty-пункта ----------


def test_regression_dirty_marker_cleared_after_discard_switch(qapp):
    tab, app, _changes, _logs = make_tab()
    base = make_scenario("base-marker", "Вечер")
    tab._add_user_scenario(base)
    custom_row = tab.list_widget.currentRow()
    assert custom_row == 2

    tab.editor.name_edit.setText("Черновик")
    assert tab._dirty is True
    assert tab.list_widget.item(custom_row).text() == "• Черновик · 1 шаг(ов)"

    tab._confirm_discard = lambda: True
    tab.list_widget.setCurrentRow(0)  # builtin night

    assert tab._current_key == ("builtin", "night")
    assert tab._dirty is False
    assert tab.list_widget.item(custom_row).text() == "Вечер · 1 шаг(ов)"
    assert not tab.list_widget.item(custom_row).text().startswith("• ")

    # Возврат к custom без dirty: загружено сохранённое имя, маркера нет.
    tab.list_widget.setCurrentRow(custom_row)
    assert tab._current_key == ("custom", base.id)
    assert tab.editor.name_edit.text() == "Вечер"
    assert tab._dirty is False
    assert tab.list_widget.item(custom_row).text() == "Вечер · 1 шаг(ов)"
    assert not tab.list_widget.item(custom_row).text().startswith("• ")
    assert app.config.custom_scenarios == [base]


def test_regression_dirty_marker_absent_after_save_and_roundtrip(qapp):
    tab, app, _changes, _logs = make_tab()
    base = make_scenario("base-save-marker", "Вечер")
    tab._add_user_scenario(base)
    custom_row = tab.list_widget.currentRow()

    tab.editor.name_edit.setText("Сохранённый")
    assert tab._dirty is True
    assert tab.list_widget.item(custom_row).text() == "• Сохранённый · 1 шаг(ов)"

    assert tab._save() is True
    assert tab._dirty is False
    assert tab.list_widget.item(custom_row).text() == "Сохранённый · 1 шаг(ов)"
    assert not tab.list_widget.item(custom_row).text().startswith("• ")
    assert app.config.custom_scenarios[0].name == "Сохранённый"

    # Переключение на builtin и обратно не возвращает маркер.
    tab.list_widget.setCurrentRow(0)
    assert tab._current_key == ("builtin", "night")
    assert tab.list_widget.item(custom_row).text() == "Сохранённый · 1 шаг(ов)"
    assert not tab.list_widget.item(custom_row).text().startswith("• ")

    tab.list_widget.setCurrentRow(custom_row)
    assert tab._current_key == ("custom", base.id)
    assert tab._dirty is False
    assert tab.editor.name_edit.text() == "Сохранённый"
    assert tab.list_widget.item(custom_row).text() == "Сохранённый · 1 шаг(ов)"
    assert not tab.list_widget.item(custom_row).text().startswith("• ")


# ---------- 6. Повторы и шаги через редактор ----------


def test_editor_repeat_modes_and_steps_saved_into_config(qapp):
    tab, app, changes, _logs = make_tab()
    scenario = make_scenario("scn-repeat", "Повторы")
    tab._add_user_scenario(scenario)
    editor = tab.editor

    assert editor.repeat_combo.currentData() == "once"
    assert editor.repeat_spin.isHidden() is True
    assert editor.summary_label.text() == "Шагов: 1 · Всего: 1 с"
    once = editor.scenario()
    assert once.repeat_forever is False
    assert once.repeat_count == 1

    # Повтор N раз + смена счётчика.
    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("count"))
    assert editor.repeat_spin.isHidden() is False
    editor.repeat_spin.setValue(4)
    counted = editor.scenario()
    assert counted.repeat_forever is False
    assert counted.repeat_count == 4
    assert editor.summary_label.text() == "Шагов: 1 · Всего: 1 с × 4 = 4 с"
    assert tab._dirty is True

    # Добавление шага.
    editor.add_pause_button.click()
    assert len(editor.scenario().steps) == 2
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 2 с × 4 = 8 с"

    assert tab._save() is True
    saved = app.config.custom_scenarios[0]
    assert saved.repeat_forever is False
    assert saved.repeat_count == 4
    assert [step.kind for step in saved.steps] == ["color", "pause"]
    assert tab._dirty is False
    assert "•" not in tab.list_widget.item(2).text()

    # Бесконечно.
    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("forever"))
    assert editor.repeat_spin.isHidden() is True
    forever = editor.scenario()
    assert forever.repeat_forever is True
    assert forever.repeat_count == 1
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 2 с · бесконечно"
    assert tab._save() is True
    saved = app.config.custom_scenarios[0]
    assert saved.repeat_forever is True
    assert saved.repeat_count == 1

    # Один раз.
    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("once"))
    assert editor.repeat_spin.isHidden() is True
    once_again = editor.scenario()
    assert once_again.repeat_forever is False
    assert once_again.repeat_count == 1
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 2 с"
    assert tab._save() is True
    saved = app.config.custom_scenarios[0]
    assert saved.repeat_forever is False
    assert saved.repeat_count == 1
    assert len(saved.steps) == 2
    assert len(changes) == 4  # add + 3 сохранения


# ---------- 7. Состояние запуска, прогресс, ошибка ----------


def test_set_scenario_running_toggles_controls(qapp):
    tab, _app, _changes, _logs = make_tab()
    tab._add_user_scenario(make_scenario("scn-running", "Запуск"))
    assert tab.copy_button.isEnabled() is True
    assert tab.delete_button.isEnabled() is True
    assert tab.editor.stop_button.isEnabled() is False
    assert tab.editor.form_area.isEnabled() is True

    tab.set_scenario_running(True)
    assert tab.list_widget.isEnabled() is False
    assert tab.new_button.isEnabled() is False
    assert tab.copy_button.isEnabled() is False
    assert tab.delete_button.isEnabled() is False
    assert tab.save_button.isEnabled() is False
    assert tab.editor.stop_button.isEnabled() is True
    assert tab.editor.form_area.isEnabled() is False
    assert tab.editor.run_button.isEnabled() is False
    assert tab.editor.preview_button.isEnabled() is False

    tab.set_scenario_running(False)
    assert tab.list_widget.isEnabled() is True
    assert tab.new_button.isEnabled() is True
    assert tab.copy_button.isEnabled() is True
    assert tab.delete_button.isEnabled() is True
    assert tab.save_button.isEnabled() is True
    assert tab.editor.stop_button.isEnabled() is False
    assert tab.editor.form_area.isEnabled() is True
    assert tab.editor.run_button.isEnabled() is True
    assert tab.editor.preview_button.isEnabled() is True


def test_update_progress_reset_and_set_error(qapp):
    tab, _app, _changes, _logs = make_tab()
    tab._add_user_scenario(
        make_scenario(
            "scn-progress",
            "Прогресс",
            steps=(
                ScenarioStep(kind="color", duration_sec=1.0, transition_sec=0.0),
                ScenarioStep(kind="pause", duration_sec=1.0, transition_sec=0.0),
            ),
        )
    )

    tab.update_progress(1, 2, 500, 1000)
    assert tab.editor.progress_bar.maximum() == 1000
    assert tab.editor.progress_bar.value() == 500
    assert tab.editor.progress_label.text() == "Шаг 1 из 2 · 0:00 / 0:01"
    assert "border: 2px solid #ffffff" in tab.editor._timeline_segments[0].styleSheet()
    assert "border: none" in tab.editor._timeline_segments[1].styleSheet()

    # При запуске прогресс сбрасывается.
    tab.set_scenario_running(True)
    assert tab.editor.progress_label.text() == ""
    assert tab.editor.progress_bar.maximum() == 100
    assert tab.editor.progress_bar.value() == 0

    tab.set_error("Текст ошибки")
    assert tab.editor.error_label.text() == "Текст ошибки"


# ---------- 8. Сигналы запуска/остановки/ошибок ----------


def test_editor_signals_forwarded_and_invalid_logged(qapp):
    tab, _app, _changes, logs = make_tab()
    scenario = make_scenario("scn-signals", "Сигналы")
    tab._add_user_scenario(scenario)

    runs: list[tuple[UserScenario, bool]] = []
    stops: list[bool] = []
    tab.scenario_run_requested.connect(
        lambda sc, dry_run: runs.append((sc, dry_run))
    )
    tab.scenario_stop_requested.connect(lambda: stops.append(True))

    tab.editor.run_button.click()
    assert len(runs) == 1
    started, dry_run = runs[0]
    assert dry_run is False
    assert started == scenario

    tab.editor.preview_button.click()
    assert len(runs) == 2
    preview, preview_dry = runs[1]
    assert preview_dry is True
    assert preview == scenario

    # stop_button активна только в состоянии запуска.
    tab.set_scenario_running(True)
    tab.editor.stop_button.click()
    assert stops == [True]
    tab.set_scenario_running(False)

    # Невалидный сценарий: run_requested молчит, ошибка уходит в log.
    tab.editor.name_edit.setText("")
    logs.clear()
    tab.editor.run_button.click()
    assert len(runs) == 2
    assert stops == [True]
    assert tab.editor.error_label.text() != ""
    assert logs == [tab.editor.error_label.text()]

    tab.editor.preview_button.click()
    assert len(runs) == 2
    assert len(logs) == 2
    assert logs[-1] == tab.editor.error_label.text()


# ---------- 9. refresh_slots ----------


def test_refresh_slots_updates_picker_and_preserves_selected_target(qapp):
    app, _ = make_app()  # слотов ещё нет
    tab, _app, changes, _logs = make_tab(app)
    selected_target = f"mac:{MAC1}"
    scenario = make_scenario(
        "scn-slots",
        "Слоты",
        targets=(selected_target,),
    )
    tab._add_user_scenario(scenario)
    picker = tab.editor.target_picker

    assert picker.selected_targets() == (selected_target,)
    assert "не найдено" in picker._checks[selected_target].text()

    app.update_nodes(
        default_nodes() + [node_payload(2, [strip_payload(3, MAC3)])]
    )
    assert len(app.slots) == 3

    tab.refresh_slots()

    assert list(picker._checks) == [
        f"mac:{MAC1}",
        f"mac:{MAC2}",
        f"mac:{MAC3}",
    ]
    assert all("не найдено" not in box.text() for box in picker._checks.values())
    assert picker.selected_targets() == (selected_target,)
    assert picker._checks[selected_target].isChecked() is True
    assert picker._checks[f"mac:{MAC2}"].isChecked() is False
    assert picker._checks[f"mac:{MAC3}"].isChecked() is False
    assert picker.all_check.isChecked() is False
    assert changes == [True]


def test_refresh_slots_keeps_all_selection_and_rebuilds_checks(qapp):
    app, _ = make_app(default_nodes())
    tab, _app, _changes, _logs = make_tab(app)
    tab._add_user_scenario(make_scenario("scn-all-slots", "Все ленты"))
    picker = tab.editor.target_picker
    assert picker.selected_targets() == ("all",)
    assert list(picker._checks) == [f"mac:{MAC1}", f"mac:{MAC2}"]

    app.update_nodes(four_strip_nodes())
    tab.refresh_slots()

    assert list(picker._checks) == [
        f"mac:aa:bb:cc:dd:ee:0{index}" for index in range(1, 5)
    ]
    assert picker.selected_targets() == ("all",)
    assert picker.all_check.isChecked() is True
    assert all(not box.isEnabled() for box in picker._checks.values())


# ---------- 12. Регрессии ----------


def test_regression_step_card_transition_enabled_after_leaving_power_true(qapp):
    card = StepCard()
    card.set_step(
        ScenarioStep(
            kind="power",
            power=True,
            duration_sec=2.0,
            transition_sec=0.5,
        )
    )
    assert card.transition_spin.isEnabled() is False

    card.kind_combo.setCurrentIndex(card.kind_combo.findData("color"))
    assert card.transition_spin.isHidden() is False
    assert card.transition_spin.isEnabled() is True

    # При возврате на power с выключением переход снова доступен.
    card.set_step(
        ScenarioStep(
            kind="power",
            power=True,
            duration_sec=2.0,
            transition_sec=0.5,
        )
    )
    assert card.transition_spin.isEnabled() is False
    card.power_combo.setCurrentIndex(1)  # False
    assert card.transition_spin.isEnabled() is True

    # Переключение с power/True на brightness тоже включает переход.
    card.power_combo.setCurrentIndex(0)  # True -> disabled
    assert card.transition_spin.isEnabled() is False
    card.kind_combo.setCurrentIndex(card.kind_combo.findData("brightness"))
    assert card.transition_spin.isEnabled() is True


def test_regression_editor_progress_label_clamps_to_total(qapp):
    editor = ScenarioEditor()
    for kind in ("color", "pause", "brightness"):
        editor._add_step(kind)

    editor.set_progress(2, 3, 6000, 5000)

    assert editor.progress_label.text() == "Шаг 2 из 3 · 0:05 / 0:05"
    assert editor.progress_bar.maximum() == 5000
    assert editor.progress_bar.value() == 5000


# ---------- 10-11. Связка с MainWindow и closeEvent ----------


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(devices_tab_module, "list_ports", lambda: [])
    win = MainWindow(config_path=tmp_path / "cfg.json", start_link=False)
    yield win
    win.animations.cancel()
    win.scenarios._dirty = False
    win._force_quit = True
    win.voice.stop()
    win.link.stop()
    win._night_timer.stop()
    win._status_timer.stop()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def prepare_window(window: MainWindow) -> UserScenario:
    window.app.update_nodes(four_strip_nodes())
    window.scenarios.refresh_slots()
    assert len(window.app.slots) == 4
    scenario = make_scenario(
        "scn-main",
        "Главный",
        steps=(
            ScenarioStep(
                kind="color",
                rgb=(10, 20, 30),
                bright=80,
                duration_sec=2.0,
                transition_sec=0.0,
            ),
        ),
    )
    window.scenarios._add_user_scenario(scenario)
    return scenario


def test_main_window_scenario_run_tick_progress_and_stop(window, qapp):
    prepare_window(window)
    scenarios = window.scenarios
    editor = scenarios.editor

    editor.run_button.click()

    assert window.animations.active is True
    assert window.animations._kind == "scenario"
    assert scenarios._running is True
    assert scenarios.list_widget.isEnabled() is False
    assert scenarios.new_button.isEnabled() is False
    assert scenarios.copy_button.isEnabled() is False
    assert scenarios.delete_button.isEnabled() is False
    assert scenarios.save_button.isEnabled() is False
    assert editor.form_area.isEnabled() is False
    assert editor.stop_button.isEnabled() is True

    # Ручной тик обновляет прогресс и состояние лент.
    window.animations._tick()
    assert editor.progress_bar.maximum() == 2000
    assert editor.progress_bar.value() == 100
    assert editor.progress_label.text() == "Шаг 1 из 1 · 0:00 / 0:02"
    assert window.app.slots[0].power is True
    assert window.app.slots[0].rgb == (10, 20, 30)
    assert window.app.slots[0].bright == 80

    editor.stop_button.click()

    assert window.animations.active is False
    assert scenarios._running is False
    assert scenarios.list_widget.isEnabled() is True
    assert scenarios.new_button.isEnabled() is True
    assert scenarios.copy_button.isEnabled() is True
    assert scenarios.delete_button.isEnabled() is True
    assert scenarios.save_button.isEnabled() is True
    assert editor.form_area.isEnabled() is True
    assert editor.stop_button.isEnabled() is False


def test_main_window_start_fade_cancels_scenario_and_unlocks(window):
    prepare_window(window)
    scenarios = window.scenarios
    editor = scenarios.editor

    editor.run_button.click()
    assert window.animations.active is True
    assert window.animations._kind == "scenario"
    assert scenarios._running is True

    window._start_fade(0)

    assert window.animations.active is True
    assert window.animations._kind == "fade"
    assert window.animations._scenario_slots == []
    assert scenarios._running is False
    assert scenarios.list_widget.isEnabled() is True
    assert scenarios.new_button.isEnabled() is True
    assert scenarios.copy_button.isEnabled() is True
    assert scenarios.delete_button.isEnabled() is True
    assert scenarios.save_button.isEnabled() is True
    assert editor.form_area.isEnabled() is True
    assert editor.stop_button.isEnabled() is False


def test_main_window_on_animation_finished_unlocks_tab(window):
    prepare_window(window)
    scenarios = window.scenarios
    editor = scenarios.editor

    editor.run_button.click()
    assert scenarios._running is True
    assert scenarios.list_widget.isEnabled() is False
    assert editor.stop_button.isEnabled() is True

    window._on_animation_finished("scenario")

    assert scenarios._running is False
    assert scenarios.list_widget.isEnabled() is True
    assert scenarios.new_button.isEnabled() is True
    assert scenarios.copy_button.isEnabled() is True
    assert scenarios.delete_button.isEnabled() is True
    assert scenarios.save_button.isEnabled() is True
    assert editor.form_area.isEnabled() is True
    assert editor.stop_button.isEnabled() is False
    assert "Анимация завершена" in window.control.log_view.toPlainText()


def test_main_window_start_scenario_without_slots_logs_error(window):
    scenario = make_scenario(
        "scn-noslots",
        "Без слотов",
        targets=("all",),
        steps=(
            ScenarioStep(
                kind="color",
                rgb=(1, 2, 3),
                bright=50,
                duration_sec=1.0,
                transition_sec=0.0,
            ),
        ),
    )
    window.app.slots = []
    window.control.log_view.clear()

    window._start_scenario(scenario)

    message = window.animations.last_error
    assert message != ""
    assert window.scenarios.editor.error_label.text() == message
    assert message in window.control.log_view.toPlainText()
    assert window.animations.active is False
    assert window.scenarios._running is False


def test_close_event_unsaved_changes_respects_question(window, qapp, monkeypatch):
    window.show()
    qapp.processEvents()
    assert window.isVisible() is True

    window.scenarios._add_user_scenario(make_scenario("scn-close", "Вечер"))
    window.scenarios.editor.name_edit.setText("Черновик")
    assert window.scenarios.has_unsaved_changes() is True

    no_calls: list[tuple] = []

    def fake_no(*args, **_kwargs):
        no_calls.append(args)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", fake_no)
    assert window.close() is False
    assert window.isVisible() is True
    assert len(no_calls) == 1
    assert window.scenarios.has_unsaved_changes() is True
    assert window.scenarios.editor.name_edit.text() == "Черновик"

    yes_calls: list[tuple] = []

    def fake_yes(*args, **_kwargs):
        yes_calls.append(args)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", fake_yes)
    assert window.close() is True
    assert window.isVisible() is False
    assert len(yes_calls) == 1


