"""Offscreen-тесты редактора пользовательских сценариев.

Покрывают format_seconds, TargetPicker, StepCard и ScenarioEditor из
ledhub/ui/qt/scenario_editor.py. Приложение не запускается: используются
StripSlot/UserScenario/ScenarioStep и ручные вызовы методов Qt-виджетов.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from ledhub.app import StripSlot
from ledhub.config import (
    MAX_SCENARIO_STEPS,
    ScenarioStep,
    UserScenario,
)
from ledhub.ui.qt.scenario_editor import (
    ScenarioEditor,
    StepCard,
    TargetPicker,
    format_seconds,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


# ---------- вспомогательные данные ----------

MAC1 = "aa:bb:cc:dd:ee:01"
MAC2 = "aa:bb:cc:dd:ee:02"
MAC3 = "aa:bb:cc:dd:ee:03"


def make_slots() -> list[StripSlot]:
    return [
        StripSlot(
            node=1, strip=1, mac=MAC1, online=True, node_online=True
        ),
        StripSlot(
            node=1, strip=2, mac="", online=True, node_online=True
        ),
        StripSlot(
            node=2, strip=1, mac=MAC2, online=False, node_online=False
        ),
    ]


def connect_changed(widget) -> list[bool]:
    events: list[bool] = []
    widget.changed.connect(lambda: events.append(True))
    return events


# ---------- 1. format_seconds ----------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (2.0, "2 с"),
        (2.5, "2.5 с"),
        (0.1, "0.1 с"),
        (0.0, "0 с"),
        (1.0, "1 с"),
        (10.5, "10.5 с"),
    ],
)
def test_format_seconds(qapp, value, expected):
    assert format_seconds(value) == expected


# ---------- 2. TargetPicker ----------


def test_target_picker_default_selects_all(qapp):
    picker = TargetPicker()
    picker.set_slots(make_slots())

    assert picker.selected_targets() == ("all",)
    assert picker.all_check.isChecked() is True
    assert list(picker._checks) == [f"mac:{MAC1}", "node:1:2", f"mac:{MAC2}"]
    assert picker._empty_label.isHidden() is True

    first_text = picker._checks[f"mac:{MAC1}"].text()
    assert "Узел 1, слот 1" in first_text
    assert MAC1 in first_text
    assert "ONLINE" in first_text
    assert "не найдено" not in first_text

    second_text = picker._checks["node:1:2"].text()
    assert "Узел 1, слот 2" in second_text
    assert "ONLINE" in second_text

    offline_text = picker._checks[f"mac:{MAC2}"].text()
    assert "ONLINE" not in offline_text
    assert "не найдено" not in offline_text

    # При выбранном all конкретные чекбоксы заблокированы и сняты.
    assert all(not box.isEnabled() for box in picker._checks.values())
    assert all(not box.isChecked() for box in picker._checks.values())


def test_target_picker_set_targets_without_changed_and_all_toggle(qapp):
    picker = TargetPicker()
    picker.set_slots(make_slots())
    events = connect_changed(picker)

    picker.set_targets(("node:1:2",))
    assert picker.selected_targets() == ("node:1:2",)
    assert picker.all_check.isChecked() is False
    assert picker._checks["node:1:2"].isChecked() is True
    assert picker._checks[f"mac:{MAC1}"].isChecked() is False
    assert picker._checks[f"mac:{MAC2}"].isChecked() is False
    assert all(box.isEnabled() for box in picker._checks.values())
    assert events == []  # set_targets не эмитит changed

    # Включение all блокирует конкретные чекбоксы и эмитит changed.
    picker.all_check.setChecked(True)
    assert picker.selected_targets() == ("all",)
    assert all(not box.isEnabled() for box in picker._checks.values())
    assert events == [True]

    # Снятие all разблокирует конкретные чекбоксы и эмитит changed.
    picker.all_check.setChecked(False)
    assert all(box.isEnabled() for box in picker._checks.values())
    assert events == [True, True]
    # Ранее отмеченная лента осталась отмеченной.
    assert picker.selected_targets() == ("node:1:2",)

    # Снятие всех конкретных галочек даёт пустой выбор.
    picker._checks["node:1:2"].setChecked(False)
    assert picker.selected_targets() == ()
    assert events == [True, True, True]


def test_target_picker_uncheck_all_and_specific_gives_empty(qapp):
    picker = TargetPicker()
    picker.set_slots(make_slots(), selected=("node:1:2",))
    assert picker.selected_targets() == ("node:1:2",)

    picker.all_check.setChecked(False)
    picker._checks["node:1:2"].setChecked(False)
    assert picker.selected_targets() == ()

    # Из состояния по умолчанию (all) тоже можно прийти к пустому выбору.
    picker2 = TargetPicker()
    picker2.set_slots(make_slots())
    assert picker2.selected_targets() == ("all",)
    picker2.all_check.setChecked(False)
    assert picker2.selected_targets() == ()


def test_target_picker_set_slots_preserves_selection(qapp):
    slots = make_slots()
    picker = TargetPicker()
    picker.set_slots(slots)
    picker.set_targets(("node:1:2",))
    events = connect_changed(picker)

    picker.set_slots(slots)
    assert picker.selected_targets() == ("node:1:2",)
    assert picker._checks["node:1:2"].isChecked()
    assert not picker.all_check.isChecked()
    assert events == []

    # Выбор all тоже сохраняется при повторном set_slots.
    picker_all = TargetPicker()
    picker_all.set_slots(slots)
    picker_all.set_slots(slots)
    assert picker_all.selected_targets() == ("all",)


def test_target_picker_missing_saved_target_shown_as_not_found(qapp):
    slots = make_slots()
    picker = TargetPicker()
    picker.set_slots(slots, selected=("node:9:9",))

    assert "node:9:9" in picker._checks
    missing = picker._checks["node:9:9"]
    assert "node:9:9" in missing.text()
    assert "не найдено" in missing.text()
    assert missing.isChecked() is True
    assert picker.all_check.isChecked() is False
    assert picker.selected_targets() == ("node:9:9",)

    # Сохранённый выбор, пропавший после обновления списка лент.
    picker2 = TargetPicker()
    picker2.set_slots(slots, selected=("node:1:2",))
    assert picker2.selected_targets() == ("node:1:2",)
    picker2.set_slots([slots[0]])
    assert "node:1:2" in picker2._checks
    assert "не найдено" in picker2._checks["node:1:2"].text()
    assert picker2.selected_targets() == ("node:1:2",)


def test_target_picker_empty_slots_shows_empty_label(qapp):
    picker = TargetPicker()
    picker.set_slots(make_slots())
    assert picker._empty_label.isHidden() is True

    picker.set_slots([])
    assert picker._empty_label.isHidden() is False
    assert picker._checks == {}
    assert picker._order == []
    assert picker.selected_targets() == ("all",)

    picker.set_slots(make_slots())
    assert picker._empty_label.isHidden() is True
    assert len(picker._checks) == 3


# ---------- 3. StepCard ----------

ROUNDTRIP_STEPS = [
    ScenarioStep(
        kind="color",
        rgb=(12, 34, 56),
        bright=77,
        power=True,
        duration_sec=1.5,
        transition_sec=0.5,
    ),
    ScenarioStep(
        kind="brightness",
        rgb=(1, 2, 3),
        bright=42,
        power=True,
        duration_sec=2.5,
        transition_sec=0.5,
    ),
    ScenarioStep(
        kind="power",
        rgb=(9, 8, 7),
        bright=33,
        power=False,
        duration_sec=1.5,
        transition_sec=0.5,
    ),
    ScenarioStep(
        kind="power",
        rgb=(9, 8, 7),
        bright=33,
        power=True,
        duration_sec=1.5,
        transition_sec=0.5,
    ),
    ScenarioStep(
        kind="pause",
        rgb=(2, 3, 4),
        bright=55,
        power=True,
        duration_sec=1.5,
        transition_sec=0.0,
        count=2,
        period_sec=1.0,
    ),
    ScenarioStep(
        kind="blink",
        rgb=(200, 150, 100),
        bright=66,
        power=False,
        duration_sec=2.0,
        transition_sec=0.0,
        count=4,
        period_sec=0.5,
    ),
]


@pytest.mark.parametrize("step", ROUNDTRIP_STEPS, ids=lambda s: f"{s.kind}-{s.power}")
def test_step_card_roundtrip_all_kinds(qapp, step):
    card = StepCard()
    card.set_step(step)
    assert card.kind_combo.currentData() == step.kind
    assert card.step() == step


def test_step_card_blink_duration_and_zero_transition(qapp):
    card = StepCard()
    blink = ScenarioStep(
        kind="blink",
        rgb=(10, 20, 30),
        bright=77,
        power=True,
        duration_sec=7.0,
        transition_sec=3.0,
        count=4,
        period_sec=0.5,
    )
    card.set_step(blink)

    assert card.blink_info.isHidden() is False
    assert card.blink_info.text() == "Итого: 2 с"
    result = card.step()
    assert result.kind == "blink"
    assert result.duration_sec == 2.0  # count * period
    assert result.transition_sec == 0.0
    assert result.count == 4
    assert result.period_sec == 0.5
    assert result.rgb == (10, 20, 30)
    assert result.bright == 77

    # pause: переход всегда 0.
    card.set_step(
        ScenarioStep(
            kind="pause", duration_sec=1.5, transition_sec=2.0
        )
    )
    assert card.blink_info.isHidden() is True
    pause = card.step()
    assert pause.kind == "pause"
    assert pause.duration_sec == 1.5
    assert pause.transition_sec == 0.0


def test_step_card_blink_info_updates_with_fields(qapp):
    card = StepCard(
        ScenarioStep(
            kind="blink",
            count=3,
            period_sec=0.5,
            duration_sec=1.5,
            transition_sec=0.0,
        )
    )
    assert card.blink_info.isHidden() is False
    assert card.blink_info.text() == "Итого: 1.5 с"

    card.period_spin.setValue(1.0)
    assert card.blink_info.text() == "Итого: 3 с"
    assert card.step().duration_sec == 3.0

    card.count_spin.setValue(2)
    assert card.blink_info.text() == "Итого: 2 с"
    assert card.step().duration_sec == 2.0

    # На не-blink шаге информация скрыта.
    card.set_step(ScenarioStep(kind="color", duration_sec=1.0))
    assert card.blink_info.isHidden() is True


def test_step_card_power_controls_transition_enabled(qapp):
    card = StepCard()
    card.set_step(
        ScenarioStep(
            kind="power", power=True, duration_sec=2.0, transition_sec=0.0
        )
    )
    assert card.power_combo.currentData() is True
    assert card.transition_spin.isEnabled() is False

    # Переключение на «Выключить» разблокирует переход.
    card.power_combo.setCurrentIndex(1)
    assert card.power_combo.currentData() is False
    assert card.transition_spin.isEnabled() is True
    assert card.step().power is False

    # И наоборот: power=False из set_step -> enabled.
    card.set_step(
        ScenarioStep(
            kind="power", power=False, duration_sec=2.0, transition_sec=0.5
        )
    )
    assert card.transition_spin.isEnabled() is True
    assert card.power_combo.currentData() is False

    # power=True из set_step -> disabled.
    card.set_step(
        ScenarioStep(
            kind="power", power=True, duration_sec=2.0, transition_sec=0.5
        )
    )
    assert card.transition_spin.isEnabled() is False


def test_step_card_transition_clamped_when_duration_decreases(qapp):
    card = StepCard()
    card.set_step(
        ScenarioStep(kind="color", duration_sec=2.0, transition_sec=1.5)
    )
    assert card.duration_spin.value() == 2.0
    assert card.transition_spin.value() == 1.5
    assert card.transition_spin.maximum() == 2.0

    card.duration_spin.setValue(0.5)
    assert card.duration_spin.value() == 0.5
    assert card.transition_spin.maximum() == 0.5
    assert card.transition_spin.value() <= 0.5
    step = card.step()
    assert step.duration_sec == 0.5
    assert step.transition_sec <= step.duration_sec

    # Если переход меньше новой длительности, он сохраняется.
    card.set_step(
        ScenarioStep(kind="color", duration_sec=3.0, transition_sec=0.5)
    )
    card.duration_spin.setValue(1.0)
    assert card.transition_spin.value() == 0.5
    assert card.step().transition_sec == 0.5


def test_step_card_button_signals(qapp):
    card = StepCard()
    cases = [
        ("btn_up", "up_requested"),
        ("btn_down", "down_requested"),
        ("btn_dup", "duplicate_requested"),
        ("btn_del", "remove_requested"),
    ]
    for button_name, signal_name in cases:
        events: list[bool] = []
        getattr(card, signal_name).connect(lambda: events.append(True))
        getattr(card, button_name).click()
        assert events == [True], signal_name


def test_step_card_changed_on_kind_and_fields(qapp):
    card = StepCard()
    events = connect_changed(card)
    card.set_step(ScenarioStep(kind="color", duration_sec=2.0))
    assert events == []  # set_step не эмитит changed

    card.bright_spin.setValue(50)
    assert len(events) == 1

    card.duration_spin.setValue(1.0)
    assert len(events) == 2

    card.transition_spin.setValue(0.5)
    assert len(events) == 3

    card.kind_combo.setCurrentIndex(card.kind_combo.findData("brightness"))
    assert len(events) == 4
    assert card.kind_combo.currentData() == "brightness"
    assert card.bright_spin.isHidden() is False
    assert card.duration_spin.isHidden() is False
    assert card.transition_spin.isHidden() is False
    assert card.color_button.isHidden() is True
    assert card.power_combo.isHidden() is True

    card.kind_combo.setCurrentIndex(card.kind_combo.findData("pause"))
    assert len(events) == 5
    assert card.duration_spin.isHidden() is False
    assert card.bright_spin.isHidden() is True
    assert card.transition_spin.isHidden() is True
    assert card.color_button.isHidden() is True

    card.kind_combo.setCurrentIndex(card.kind_combo.findData("blink"))
    assert len(events) == 6
    assert card.color_button.isHidden() is False
    assert card.bright_spin.isHidden() is False
    assert card.count_spin.isHidden() is False
    assert card.period_spin.isHidden() is False
    assert card.blink_info.isHidden() is False
    assert card.duration_spin.isHidden() is True

    card.count_spin.setValue(5)
    assert len(events) == 7
    assert card.blink_info.text() == "Итого: 2.5 с"

    card.period_spin.setValue(0.4)
    assert len(events) == 8
    assert card.step().duration_sec == 2.0

    card.kind_combo.setCurrentIndex(card.kind_combo.findData("power"))
    assert len(events) == 9
    assert card.power_combo.isHidden() is False
    assert card.duration_spin.isHidden() is False
    assert card.transition_spin.isHidden() is False

    card.power_combo.setCurrentIndex(1)  # False -> transition enabled
    assert len(events) == 10
    assert card.transition_spin.isEnabled() is True

    card.power_combo.setCurrentIndex(0)  # True -> transition disabled
    assert len(events) == 11
    assert card.transition_spin.isEnabled() is False

    card.kind_combo.setCurrentIndex(card.kind_combo.findData("color"))
    assert len(events) == 12
    assert card.color_button.isHidden() is False
    assert card.bright_spin.isHidden() is False


# ---------- 4-6. ScenarioEditor ----------


def sample_steps() -> tuple[ScenarioStep, ...]:
    return (
        ScenarioStep(
            kind="color",
            rgb=(10, 20, 30),
            bright=80,
            duration_sec=2.0,
            transition_sec=0.5,
        ),
        ScenarioStep(
            kind="brightness",
            bright=40,
            duration_sec=1.0,
            transition_sec=0.5,
        ),
        ScenarioStep(
            kind="power",
            power=False,
            duration_sec=1.5,
            transition_sec=0.5,
        ),
        ScenarioStep(kind="pause", duration_sec=0.5, transition_sec=0.0),
        ScenarioStep(
            kind="blink",
            rgb=(100, 150, 200),
            bright=70,
            power=True,
            count=4,
            period_sec=0.5,
            duration_sec=2.0,
            transition_sec=0.0,
        ),
    )


def make_valid_editor(slots: list[StripSlot]) -> ScenarioEditor:
    editor = ScenarioEditor()
    editor.set_slots(slots)
    editor.name_edit.setText("Тестовый сценарий")
    editor._add_step("color")
    return editor


def ordered_steps() -> tuple[ScenarioStep, ...]:
    return (
        ScenarioStep(
            kind="color",
            rgb=(10, 0, 0),
            bright=100,
            duration_sec=1.0,
            transition_sec=0.0,
        ),
        ScenarioStep(
            kind="brightness",
            bright=50,
            duration_sec=2.0,
            transition_sec=0.0,
        ),
        ScenarioStep(kind="pause", duration_sec=3.0, transition_sec=0.0),
    )


def set_editor_steps(
    editor: ScenarioEditor, slots: list[StripSlot], *steps: ScenarioStep
) -> UserScenario:
    scenario = UserScenario(
        id="scn-order",
        name="Порядок",
        targets=("all",),
        steps=tuple(steps),
    )
    editor.set_scenario(scenario, slots)
    return scenario


def test_editor_set_scenario_roundtrip(qapp):
    slots = make_slots()
    scenario = UserScenario(
        id="scn-42",
        name="Вечер",
        targets=("node:1:2",),
        repeat_forever=False,
        repeat_count=1,
        steps=sample_steps(),
    )
    editor = ScenarioEditor()
    events = connect_changed(editor)

    editor.set_scenario(scenario, slots)

    assert events == []  # set_scenario не эмитит changed
    assert editor._scenario_id == "scn-42"
    assert editor.name_edit.text() == "Вечер"
    assert editor.target_picker.selected_targets() == ("node:1:2",)
    assert len(editor._cards) == 5
    assert [card.step() for card in editor._cards] == list(sample_steps())
    assert editor.scenario() == scenario
    assert editor.steps_count_label.text() == "Шагов: 5"
    assert editor.summary_label.text() == "Шагов: 5 · Всего: 7 с"
    assert len(editor._timeline_segments) == 5
    assert editor.error_label.text() == ""
    assert editor.progress_label.text() == ""


@pytest.mark.parametrize(
    (
        "mode",
        "repeat_forever",
        "repeat_count",
        "expected_summary",
        "spin_hidden",
    ),
    [
        (
            "once",
            False,
            1,
            "Шагов: 2 · Всего: 3 с",
            True,
        ),
        (
            "count",
            False,
            3,
            "Шагов: 2 · Всего: 3 с × 3 = 9 с",
            False,
        ),
        (
            "forever",
            True,
            1,
            "Шагов: 2 · Всего: 3 с · бесконечно",
            True,
        ),
    ],
)
def test_editor_summary_for_once_count_forever(
    qapp,
    mode,
    repeat_forever,
    repeat_count,
    expected_summary,
    spin_hidden,
):
    slots = make_slots()
    steps = (
        ScenarioStep(
            kind="color",
            rgb=(255, 0, 0),
            duration_sec=2.0,
            transition_sec=0.0,
        ),
        ScenarioStep(kind="pause", duration_sec=1.0, transition_sec=0.0),
    )
    scenario = UserScenario(
        id="scn-summary",
        name="Сводка",
        targets=("all",),
        repeat_forever=repeat_forever,
        repeat_count=repeat_count,
        steps=steps,
    )
    editor = ScenarioEditor()
    editor.set_scenario(scenario, slots)

    assert editor.repeat_combo.currentData() == mode
    assert editor.repeat_spin.isHidden() is spin_hidden
    assert editor.repeat_spin.value() == repeat_count
    assert editor.steps_count_label.text() == "Шагов: 2"
    assert editor.summary_label.text() == expected_summary
    assert len(editor._timeline_segments) == 2
    restored = editor.scenario()
    assert restored.repeat_forever is repeat_forever
    assert restored.repeat_count == (repeat_count if mode == "count" else 1)
    assert restored.steps == steps


@pytest.mark.parametrize(
    ("kind", "expected_duration", "expected_total"),
    [
        ("color", 2.0, "2 с"),
        ("brightness", 2.0, "2 с"),
        ("power", 2.0, "2 с"),
        ("pause", 1.0, "1 с"),
        ("blink", 1.5, "1.5 с"),
    ],
)
def test_editor_add_step_each_kind(qapp, kind, expected_duration, expected_total):
    editor = ScenarioEditor()
    editor.set_slots(make_slots())
    editor.name_edit.setText("Шаги")

    editor._add_step(kind)

    assert len(editor._cards) == 1
    card = editor._cards[0]
    step = card.step()
    assert step.kind == kind
    assert step.duration_sec == expected_duration
    assert card.title_label.text() == "Шаг 1"
    assert editor.steps_count_label.text() == "Шагов: 1"
    assert editor.summary_label.text() == f"Шагов: 1 · Всего: {expected_total}"
    assert len(editor._timeline_segments) == 1
    assert editor.error_label.text() == ""


def test_editor_add_step_buttons_add_all_kinds(qapp):
    editor = ScenarioEditor()
    editor.set_slots(make_slots())

    for button in (
        editor.add_color_button,
        editor.add_bright_button,
        editor.add_blink_button,
        editor.add_pause_button,
        editor.add_power_button,
    ):
        button.click()

    assert [card.step().kind for card in editor._cards] == [
        "color",
        "brightness",
        "blink",
        "pause",
        "power",
    ]
    assert [card.title_label.text() for card in editor._cards] == [
        f"Шаг {index}" for index in range(1, 6)
    ]
    assert len(editor._timeline_segments) == 5
    assert editor.steps_count_label.text() == "Шагов: 5"
    assert editor.summary_label.text() == "Шагов: 5 · Всего: 8.5 с"


def test_editor_duplicate_card_inserts_copy_next(qapp):
    slots = make_slots()
    editor = ScenarioEditor()
    editor.set_slots(slots)
    set_editor_steps(editor, slots, *ordered_steps())
    events = connect_changed(editor)

    first = editor._cards[0]
    editor._duplicate_card(first)

    assert [card.step().kind for card in editor._cards] == [
        "color",
        "color",
        "brightness",
        "pause",
    ]
    assert editor._cards[0] is first
    assert editor._cards[1] is not first
    assert editor._cards[1].step() == first.step()
    assert [card.title_label.text() for card in editor._cards] == [
        f"Шаг {index}" for index in range(1, 5)
    ]
    assert len(editor._timeline_segments) == 4
    assert editor.summary_label.text() == "Шагов: 4 · Всего: 7 с"
    assert events == [True]

    # Дублирование последней вставляет копию после неё.
    last = editor._cards[-1]
    editor._duplicate_card(last)
    assert [card.step().kind for card in editor._cards] == [
        "color",
        "color",
        "brightness",
        "pause",
        "pause",
    ]
    assert editor._cards[-2] is last
    assert editor._cards[-1] is not last
    assert editor._cards[-1].step() == last.step()
    assert len(editor._timeline_segments) == 5
    assert editor.summary_label.text() == "Шагов: 5 · Всего: 10 с"
    assert events == [True, True]


def test_editor_move_card_reorders_and_respects_bounds(qapp):
    slots = make_slots()
    editor = ScenarioEditor()
    editor.set_slots(slots)
    set_editor_steps(editor, slots, *ordered_steps())
    events = connect_changed(editor)

    a, b, c = editor._cards
    editor._move_card(b, -1)

    assert [card.step().kind for card in editor._cards] == [
        "brightness",
        "color",
        "pause",
    ]
    assert editor._cards[0] is b
    assert editor._cards[1] is a
    assert editor._cards[2] is c
    assert [card.title_label.text() for card in editor._cards] == [
        "Шаг 1",
        "Шаг 2",
        "Шаг 3",
    ]
    assert editor._cards[0].btn_up.isEnabled() is False
    assert editor._cards[0].btn_down.isEnabled() is True
    assert editor._cards[1].btn_up.isEnabled() is True
    assert editor._cards[1].btn_down.isEnabled() is True
    assert editor._cards[2].btn_up.isEnabled() is True
    assert editor._cards[2].btn_down.isEnabled() is False
    assert len(editor._timeline_segments) == 3
    assert events == [True]

    # Первая вверх и последняя вниз не меняют порядок и не эмитят changed.
    order_before = list(editor._cards)
    editor._move_card(editor._cards[0], -1)
    editor._move_card(editor._cards[-1], 1)
    assert editor._cards == order_before
    assert [card.step().kind for card in editor._cards] == [
        "brightness",
        "color",
        "pause",
    ]
    assert events == [True]

    # Перемещение вниз из середины.
    editor._move_card(editor._cards[1], 1)
    assert [card.step().kind for card in editor._cards] == [
        "brightness",
        "pause",
        "color",
    ]
    assert [card.title_label.text() for card in editor._cards] == [
        "Шаг 1",
        "Шаг 2",
        "Шаг 3",
    ]
    assert events == [True, True]


def test_editor_remove_card_and_guard_last(qapp):
    slots = make_slots()
    editor = ScenarioEditor()
    editor.set_slots(slots)
    set_editor_steps(editor, slots, *ordered_steps()[:2])
    events = connect_changed(editor)
    errors: list[str] = []
    editor.error_occurred.connect(errors.append)

    first = editor._cards[0]
    editor._remove_card(first)

    assert len(editor._cards) == 1
    assert editor._cards[0].step().kind == "brightness"
    assert editor._cards[0].title_label.text() == "Шаг 1"
    assert editor._cards[0].btn_up.isEnabled() is False
    assert editor._cards[0].btn_down.isEnabled() is False
    assert len(editor._timeline_segments) == 1
    assert editor.summary_label.text() == "Шагов: 1 · Всего: 2 с"
    assert events == [True]
    assert errors == []

    remaining = editor._cards[0]
    editor._remove_card(remaining)

    assert len(editor._cards) == 1
    assert editor._cards[0] is remaining
    assert editor.error_label.text() != ""
    assert errors == [editor.error_label.text()]
    assert events == [True]
    assert len(editor._timeline_segments) == 1


def test_editor_step_limit_32(qapp):
    editor = ScenarioEditor()
    editor.set_slots(make_slots())
    errors: list[str] = []
    editor.error_occurred.connect(errors.append)

    for _ in range(MAX_SCENARIO_STEPS):
        editor._add_step("pause")

    assert len(editor._cards) == MAX_SCENARIO_STEPS == 32
    assert errors == []
    assert editor.steps_count_label.text() == "Шагов: 32"
    assert len(editor._timeline_segments) == 32

    editor._add_step("color")
    assert len(editor._cards) == 32
    assert editor.error_label.text() != ""
    assert errors == [editor.error_label.text()]
    assert len(editor._timeline_segments) == 32

    editor._duplicate_card(editor._cards[0])
    assert len(editor._cards) == 32
    assert len(errors) == 2
    assert errors[-1] == editor.error_label.text()


def test_editor_validate_failures_and_success(qapp):
    slots = make_slots()
    editor = make_valid_editor(slots)
    errors: list[str] = []
    editor.error_occurred.connect(errors.append)

    assert editor.validate() is True
    assert editor.error_label.text() == ""
    assert errors == []

    # Пустое имя.
    editor.name_edit.setText("   ")
    assert editor.validate() is False
    assert editor.error_label.text() != ""
    assert "название" in editor.error_label.text().lower()
    assert errors == [editor.error_label.text()]

    # Восстановили имя (смена поля очищает ошибку), но сняли все цели.
    editor.name_edit.setText("Снова имя")
    assert editor.error_label.text() == ""
    editor.target_picker.all_check.setChecked(False)
    assert editor.target_picker.selected_targets() == ()
    assert editor.validate() is False
    assert editor.error_label.text() != ""
    assert "лент" in editor.error_label.text().lower()
    assert len(errors) == 2
    assert errors[-1] == editor.error_label.text()

    # Нет шагов.
    no_steps = ScenarioEditor()
    no_steps.set_slots(slots)
    no_steps.name_edit.setText("Без шагов")
    no_steps_errors: list[str] = []
    no_steps.error_occurred.connect(no_steps_errors.append)
    assert no_steps.target_picker.selected_targets() == ("all",)
    assert no_steps._cards == []
    assert no_steps.validate() is False
    assert no_steps.error_label.text() != ""
    assert "шаг" in no_steps.error_label.text().lower()
    assert no_steps_errors == [no_steps.error_label.text()]

    # После добавления шага валидация проходит и очищает ошибку.
    no_steps._add_step("pause")
    assert no_steps.error_label.text() == ""
    assert no_steps.validate() is True
    assert no_steps.error_label.text() == ""
    assert no_steps_errors == [no_steps_errors[0]]


def test_editor_set_running_toggles_controls(qapp):
    editor = make_valid_editor(make_slots())
    assert editor.form_area.isEnabled() is True
    assert editor.run_button.isEnabled() is True
    assert editor.preview_button.isEnabled() is True
    assert editor.stop_button.isEnabled() is False

    editor.set_running(True)
    assert editor.form_area.isEnabled() is False
    assert editor.run_button.isEnabled() is False
    assert editor.preview_button.isEnabled() is False
    assert editor.stop_button.isEnabled() is True

    editor.set_running(False)
    assert editor.form_area.isEnabled() is True
    assert editor.run_button.isEnabled() is True
    assert editor.preview_button.isEnabled() is True
    assert editor.stop_button.isEnabled() is False


def test_editor_set_progress_and_reset(qapp):
    slots = make_slots()
    editor = ScenarioEditor()
    editor.set_slots(slots)
    set_editor_steps(editor, slots, *ordered_steps())
    assert len(editor._timeline_segments) == 3

    editor.set_progress(2, 3, 1500, 5000)

    assert editor.progress_label.text() == "Шаг 2 из 3 · 0:01 / 0:05"
    assert editor.progress_bar.minimum() == 0
    assert editor.progress_bar.maximum() == 5000
    assert editor.progress_bar.value() == 1500
    for index, (segment, base_color) in enumerate(
        zip(editor._timeline_segments, editor._timeline_colors)
    ):
        style = segment.styleSheet()
        assert base_color in style
        if index == 1:
            assert "border: 2px solid #ffffff" in style
        else:
            assert "border: none" in style
            assert "#ffffff" not in style

    # Значение и подпись прогресса зажимаются по total_ms.
    editor.set_progress(2, 3, 6000, 5000)
    assert editor.progress_bar.value() == 5000
    assert editor.progress_label.text() == "Шаг 2 из 3 · 0:05 / 0:05"

    # total_ms == 0: неопределённый прогресс и формат без total.
    editor.set_progress(1, 3, 65000, 0)
    assert editor.progress_label.text() == "Шаг 1 из 3 · 1:05"
    assert editor.progress_bar.minimum() == 0
    assert editor.progress_bar.maximum() == 0
    assert "border: 2px solid #ffffff" in editor._timeline_segments[0].styleSheet()
    assert "border: none" in editor._timeline_segments[1].styleSheet()

    editor.reset_progress()
    assert editor.progress_label.text() == ""
    assert editor.progress_bar.minimum() == 0
    assert editor.progress_bar.maximum() == 100
    assert editor.progress_bar.value() == 0
    for segment, base_color in zip(
        editor._timeline_segments, editor._timeline_colors
    ):
        style = segment.styleSheet()
        assert base_color in style
        assert "border: none" in style
        assert "#ffffff" not in style


def test_editor_run_and_preview_emit_only_when_valid(qapp):
    editor = make_valid_editor(make_slots())
    runs: list[tuple[UserScenario, bool]] = []
    errors: list[str] = []
    editor.run_requested.connect(
        lambda scenario, dry_run: runs.append((scenario, dry_run))
    )
    editor.error_occurred.connect(errors.append)

    editor.run_button.click()
    assert len(runs) == 1
    scenario, dry_run = runs[0]
    assert dry_run is False
    assert isinstance(scenario, UserScenario)
    assert scenario.name == "Тестовый сценарий"
    assert scenario.targets == ("all",)
    assert len(scenario.steps) == 1
    assert scenario.steps[0].kind == "color"
    assert editor.error_label.text() == ""
    assert errors == []

    editor.preview_button.click()
    assert len(runs) == 2
    preview, preview_dry = runs[1]
    assert preview_dry is True
    assert preview.name == scenario.name
    assert preview.targets == scenario.targets
    assert preview.steps == scenario.steps
    assert errors == []

    # Невалидный сценарий: запуск не эмитится, ошибка эмитится.
    editor.name_edit.setText("")
    editor.run_button.click()
    editor.preview_button.click()
    assert len(runs) == 2
    assert len(errors) == 2
    assert editor.error_label.text() != ""
    assert errors == [editor.error_label.text(), editor.error_label.text()]


def test_editor_repeat_modes_and_summary_updates(qapp):
    slots = make_slots()
    editor = ScenarioEditor()
    editor.set_slots(slots)
    editor.name_edit.setText("Повторы")
    editor._add_step("pause")  # 1.0 с
    editor._add_step("brightness")  # 2.0 с
    assert editor.steps_count_label.text() == "Шагов: 2"
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 3 с"
    assert editor.repeat_combo.currentData() == "once"
    assert editor.repeat_spin.isHidden() is True
    once = editor.scenario()
    assert once.repeat_forever is False
    assert once.repeat_count == 1

    editor.repeat_spin.setValue(4)
    assert editor.repeat_spin.value() == 4
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 3 с"

    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("count"))
    assert editor.repeat_spin.isHidden() is False
    assert editor.repeat_spin.isEnabled() is True
    counted = editor.scenario()
    assert counted.repeat_forever is False
    assert counted.repeat_count == 4
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 3 с × 4 = 12 с"

    editor.repeat_spin.setValue(2)
    assert editor.scenario().repeat_count == 2
    assert editor.summary_label.text() == "Шагов: 2 · Всего: 3 с × 2 = 6 с"

    # Добавление шага обновляет сводку в режиме count.
    editor._add_step("color")  # 2.0 с -> цикл 5.0 с
    assert editor.steps_count_label.text() == "Шагов: 3"
    assert editor.summary_label.text() == "Шагов: 3 · Всего: 5 с × 2 = 10 с"

    # Изменение длительности карточки обновляет сводку.
    first = editor._cards[0]  # pause 1.0 с
    first.duration_spin.setValue(1.5)
    assert editor.summary_label.text() == "Шагов: 3 · Всего: 5.5 с × 2 = 11 с"

    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("forever"))
    assert editor.repeat_spin.isHidden() is True
    forever = editor.scenario()
    assert forever.repeat_forever is True
    assert forever.repeat_count == 1
    assert editor.summary_label.text() == "Шагов: 3 · Всего: 5.5 с · бесконечно"

    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("once"))
    assert editor.repeat_spin.isHidden() is True
    back = editor.scenario()
    assert back.repeat_forever is False
    assert back.repeat_count == 1
    assert editor.summary_label.text() == "Шагов: 3 · Всего: 5.5 с"


def test_editor_changed_signal_on_form_repeat_and_steps(qapp):
    slots = make_slots()
    editor = ScenarioEditor()
    editor.set_slots(slots)
    events = connect_changed(editor)

    # Имя.
    editor.name_edit.setText("Новое имя")
    assert len(events) == 1
    editor.name_edit.setText("Новое имя 2")
    assert len(events) == 2

    # Повтор: режим и счётчик.
    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("count"))
    assert len(events) == 3
    editor.repeat_spin.setValue(3)
    assert len(events) == 4

    # Добавление шага.
    editor._add_step("color")
    assert len(events) == 5
    card = editor._cards[0]

    # Изменение поля карточки.
    card.duration_spin.setValue(3.0)
    assert len(events) == 6

    # Смена цели.
    editor.target_picker.all_check.setChecked(False)
    assert len(events) == 7

    # Дублирование, перемещение, удаление.
    editor._duplicate_card(card)
    assert len(events) == 8
    editor._move_card(editor._cards[1], -1)
    assert len(events) == 9
    editor._remove_card(editor._cards[0])
    assert len(events) == 10

    # Смена режима повтора на «бесконечно».
    editor.repeat_combo.setCurrentIndex(editor.repeat_combo.findData("forever"))
    assert len(events) == 11

    # set_scenario не эмитит changed.
    events.clear()
    editor.set_scenario(
        UserScenario(
            id="scn-silent",
            name="Тихий",
            targets=("all",),
            steps=ordered_steps(),
        ),
        slots,
    )
    assert events == []



