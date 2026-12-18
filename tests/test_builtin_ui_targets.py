"""Offscreen-тесты встроенных сценариев: явные цели лент vs легаси-адресация.

Независимый файл: свои фикстуры и вспомогательные данные, чужие не импортируются.
Проверяются TargetPicker в ночном режиме/PIR, загрузка/сохранение, refresh_slots
и связка с MainWindow._start_motion.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from ledhub.app import LedHubApp
from ledhub.config import (
    AppConfig,
    MotionScene,
    NightScene,
    ScenarioStep,
    Scenarios,
    UserScenario,
)
from ledhub.ui.qt import devices_tab as devices_tab_module
from ledhub.ui.qt.main_window import MainWindow
from ledhub.ui.qt.scenarios_tab import ScenariosTab

MAC1 = "aa:bb:cc:dd:ee:01"
MAC2 = "aa:bb:cc:dd:ee:02"
MAC3 = "aa:bb:cc:dd:ee:03"
MAC4 = "aa:bb:cc:dd:ee:04"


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


def strip_payload(strip_id: int, mac: str, *, ble: bool = True) -> dict:
    return {
        "id": strip_id,
        "ble": ble,
        "bleMac": mac,
        "power": False,
        "bright": 0,
        "r": 0,
        "g": 0,
        "b": 0,
    }


def node_payload(node_id: int, strips: list[dict], *, online: bool = True) -> dict:
    return {"id": node_id, "online": online, "strips": strips}


def four_strip_nodes() -> list[dict]:
    """4 ленты на одном узле, MAC ...01..04."""
    return [
        node_payload(
            1,
            [strip_payload(index, f"aa:bb:cc:dd:ee:0{index}") for index in range(1, 5)],
        )
    ]


def two_node_nodes() -> list[dict]:
    """4 ленты на двух узлах (по 2), MAC ...01..04."""
    return [
        node_payload(1, [strip_payload(1, MAC1), strip_payload(2, MAC2)]),
        node_payload(2, [strip_payload(1, MAC3), strip_payload(2, MAC4)]),
    ]


def make_app(
    config: AppConfig | None = None, nodes: list[dict] | None = None
) -> tuple[LedHubApp, FakeSender]:
    sender = FakeSender()
    app = LedHubApp(sender, config if config is not None else AppConfig())
    if nodes is not None:
        app.update_nodes(nodes)
    return app, sender


def make_tab(
    app: LedHubApp,
) -> tuple[ScenariosTab, list[bool], list[str]]:
    changes: list[bool] = []
    logs: list[str] = []
    tab = ScenariosTab(app, lambda: changes.append(True), logs.append)
    return tab, changes, logs


def explicit_night(*targets: str) -> NightScene:
    return NightScene(targets=tuple(targets))


# ---------- 1. Дефолт и легаси-режим ----------


def test_default_config_is_legacy_without_old_widgets(qapp):
    app, _ = make_app()
    tab, changes, logs = make_tab(app)

    assert tab._night_legacy is True
    assert tab._motion_legacy is True
    assert tab.night_picker.selected_targets() == ()
    assert tab.motion_picker.selected_targets() == ()

    night_text = tab.night_legacy_label.text()
    motion_text = tab.motion_legacy_label.text()
    assert "старая адресация" in night_text
    assert "узел 1" in night_text
    assert "старая адресация" in motion_text
    assert "лент" in motion_text and "1" in motion_text
    # Текст для легаси target=1 явно упоминает первую ленту.
    assert "лента 1" in ScenariosTab._legacy_motion_text(1)

    assert tab.night_legacy_label.isHidden() is False
    assert tab.motion_legacy_label.isHidden() is False

    for name in ("night_target", "motion_target", "s2_fade", "s2_color_button"):
        assert not hasattr(tab, name), f"старый виджет {name} не должен существовать"

    assert changes == []
    assert logs == []


# ---------- 2. Загрузка явных целей ----------


def test_load_explicit_targets_hides_legacy_labels(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            night=NightScene(targets=(f"mac:{MAC1}", "node:1:3")),
            motion=MotionScene(
                targets=(f"mac:{MAC2}",), s1_fade=7, s1_color=(4, 5, 6)
            ),
        )
    )
    app, _ = make_app(config, four_strip_nodes())
    assert len(app.slots) == 4
    tab, _changes, _logs = make_tab(app)

    assert tab.night_picker.selected_targets() == (f"mac:{MAC1}", "node:1:3")
    assert tab.motion_picker.selected_targets() == (f"mac:{MAC2}",)
    assert tab._night_legacy is False
    assert tab._motion_legacy is False
    assert tab.night_legacy_label.isHidden() is True
    assert tab.motion_legacy_label.isHidden() is True

    assert tab.s1_fade.value() == 7
    assert tab._s1_color == (4, 5, 6)


# ---------- 3. Легаси target=2 показывает эффективные s2-значения ----------


def test_legacy_target_two_shows_effective_s2_values(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            night=NightScene(target=2),
            motion=MotionScene(
                target=2,
                s1_fade=7,
                s1_color=(4, 5, 6),
                s2_fade=9,
                s2_color=(7, 8, 9),
            ),
        )
    )
    app, _ = make_app(config, four_strip_nodes())
    tab, _changes, _logs = make_tab(app)

    assert tab._motion_legacy is True
    assert tab.s1_fade.value() == 9
    assert tab._s1_color == (7, 8, 9)
    assert tab._motion_s2_fade == 9
    assert tab._motion_s2_color == (7, 8, 9)

    assert tab._night_legacy is True
    assert "узел 2" in tab.night_legacy_label.text()


# ---------- 4. Выбор реальной ленты из легаси Night и сохранение ----------


def test_select_real_strip_from_legacy_night_and_save(qapp):
    app, _ = make_app(nodes=two_node_nodes())
    tab, changes, logs = make_tab(app)
    assert tab._night_legacy is True
    assert tab.night_picker.selected_targets() == ()
    assert tab.night_legacy_label.isHidden() is False

    tab.night_picker._checks[f"mac:{MAC1}"].setChecked(True)

    assert tab._night_legacy is False
    assert tab.night_legacy_label.isHidden() is True
    assert tab.night_picker.selected_targets() == (f"mac:{MAC1}",)

    changes.clear()
    logs.clear()
    assert tab._save() is True

    assert app.config.scenarios.night.targets == (f"mac:{MAC1}",)
    assert changes == [True]
    assert "Сценарии сохранены" in logs
    assert tab.night_picker.selected_targets() != ()


# ---------- 5. Пустой выбор не сохраняется ----------


def test_empty_selection_rejected_for_night_and_motion(qapp):
    app, _ = make_app(nodes=two_node_nodes())
    tab, changes, logs = make_tab(app)

    # Ночной режим: перешли в явный режим и сняли все галочки.
    tab.night_picker._checks[f"mac:{MAC1}"].setChecked(True)
    tab.night_picker.clear_selection()
    tab._on_night_picker_changed()
    assert tab._night_legacy is False
    assert tab.night_picker.selected_targets() == ()

    config_before = app.config
    changes.clear()
    logs.clear()
    assert tab._save() is False
    assert app.config is config_before
    assert app.config.scenarios.night.targets == ()
    assert changes == []
    assert logs == ["Ночной режим: выберите хотя бы одну ленту"]

    # PIR: ночной режим валиден, у PIR сняты все галочки.
    tab.night_picker._checks[f"mac:{MAC1}"].setChecked(True)
    tab.motion_picker._checks[f"mac:{MAC2}"].setChecked(True)
    tab.motion_picker.clear_selection()
    tab._on_motion_picker_changed()
    assert tab._motion_legacy is False
    assert tab.motion_picker.selected_targets() == ()

    config_before = app.config
    changes.clear()
    logs.clear()
    assert tab._save() is False
    assert app.config is config_before
    assert changes == []
    assert logs == ["PIR: выберите хотя бы одну ленту"]


# ---------- 6. PIR: явные цели и сохранение s1/s2 ----------


def test_motion_explicit_targets_save_keeps_s2_and_legacy_target(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            night=explicit_night(f"mac:{MAC1}"),
            motion=MotionScene(
                target=0, s1_fade=5, s1_color=(255, 0, 0), s2_fade=10, s2_color=(0, 0, 255)
            ),
        )
    )
    app, _ = make_app(config, four_strip_nodes())
    tab, changes, logs = make_tab(app)
    assert tab._motion_legacy is True

    tab.motion_picker._checks[f"mac:{MAC2}"].setChecked(True)
    assert tab._motion_legacy is False
    tab.s1_fade.setValue(11)
    tab._set_s1_color((1, 2, 3), save=False)

    changes.clear()
    logs.clear()
    assert tab._save() is True

    motion = app.config.scenarios.motion
    assert motion.targets == (f"mac:{MAC2}",)
    assert motion.s1_fade == 11
    assert motion.s1_color == (1, 2, 3)
    assert motion.s2_fade == 10
    assert motion.s2_color == (0, 0, 255)
    assert motion.target == 0  # легаси-таргет не сбрасывается
    assert changes == [True]
    assert "Сценарии сохранены" in logs


# ---------- 7. Легаси PIR: target=0 и target=2 ----------


def test_legacy_motion_target_zero_saves_ui_s1_and_old_s2(qapp):
    app, _ = make_app(nodes=four_strip_nodes())
    tab, _changes, logs = make_tab(app)
    assert tab._motion_legacy is True

    old_s2 = (app.config.scenarios.motion.s2_fade, app.config.scenarios.motion.s2_color)
    assert (tab._motion_s2_fade, tab._motion_s2_color) == old_s2

    tab.s1_fade.setValue(13)
    tab._set_s1_color((9, 9, 9), save=False)
    logs.clear()
    assert tab._save() is True

    motion = app.config.scenarios.motion
    assert motion.targets == ()
    assert motion.target == 0
    assert motion.s1_fade == 13
    assert motion.s1_color == (9, 9, 9)
    assert motion.s2_fade == old_s2[0]
    assert motion.s2_color == old_s2[1]


def test_legacy_motion_target_two_saves_ui_s1_into_s2(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            motion=MotionScene(
                target=2,
                s1_fade=7,
                s1_color=(4, 5, 6),
                s2_fade=9,
                s2_color=(7, 8, 9),
            )
        )
    )
    app, _ = make_app(config, four_strip_nodes())
    tab, _changes, _logs = make_tab(app)
    assert tab._motion_legacy is True

    tab.s1_fade.setValue(12)
    tab._set_s1_color((1, 1, 1), save=False)
    assert tab._save() is True

    motion = app.config.scenarios.motion
    assert motion.targets == ()
    assert motion.target == 2
    assert motion.s1_fade == 12
    assert motion.s1_color == (1, 1, 1)
    assert motion.s2_fade == 12
    assert motion.s2_color == (1, 1, 1)


# ---------- 8. refresh_slots ----------


def test_refresh_slots_preserves_picker_and_editor_targets(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            night=NightScene(targets=(f"mac:{MAC2}",)),
            motion=MotionScene(targets=(f"mac:{MAC3}",)),
        )
    )
    app, _ = make_app(config, four_strip_nodes())
    tab, _changes, _logs = make_tab(app)
    scenario = UserScenario(
        id="scn-refresh",
        name="Обновление",
        targets=(f"mac:{MAC4}",),
        steps=(ScenarioStep(kind="color", duration_sec=1.0, transition_sec=0.0),),
    )
    tab._add_user_scenario(scenario)
    assert tab.editor.target_picker.selected_targets() == (f"mac:{MAC4}",)

    # Другой порядок слотов, те же MAC.
    reversed_nodes = [
        node_payload(
            1,
            [
                strip_payload(4, MAC4),
                strip_payload(3, MAC3),
                strip_payload(2, MAC2),
                strip_payload(1, MAC1),
            ],
        )
    ]
    app.update_nodes(reversed_nodes)
    tab.refresh_slots()

    assert tab.night_picker.selected_targets() == (f"mac:{MAC2}",)
    assert tab.motion_picker.selected_targets() == (f"mac:{MAC3}",)
    assert tab.editor.target_picker.selected_targets() == (f"mac:{MAC4}",)
    assert all(
        "не найдено" not in box.text()
        for box in tab.night_picker._checks.values()
    )

    # Пропал слот выбранной цели -> отдельный чекбокс «не найдено», выбор сохранён.
    app.update_nodes(
        [node_payload(1, [strip_payload(1, MAC1), strip_payload(2, MAC2)])]
    )
    tab.refresh_slots()

    assert tab.night_picker.selected_targets() == (f"mac:{MAC2}",)
    assert tab.editor.target_picker.selected_targets() == (f"mac:{MAC4}",)
    missing = tab.editor.target_picker._checks[f"mac:{MAC4}"]
    assert "не найдено" in missing.text()
    assert missing.isChecked() is True

    # Офлайн-узел помечается OFFLINE.
    app.update_nodes(
        [
            node_payload(1, [strip_payload(1, MAC1), strip_payload(2, MAC2)]),
            node_payload(3, [strip_payload(1, "aa:bb:cc:dd:ee:99")], online=False),
        ]
    )
    tab.refresh_slots()
    offline = tab.night_picker._checks["mac:aa:bb:cc:dd:ee:99"]
    assert "OFFLINE" in offline.text()


def test_refresh_slots_keeps_legacy_pickers_empty_and_labels_visible(qapp):
    app, _ = make_app(nodes=four_strip_nodes())
    tab, _changes, _logs = make_tab(app)
    assert tab._night_legacy is True
    assert tab._motion_legacy is True

    app.update_nodes(two_node_nodes())
    tab.refresh_slots()

    assert tab._night_legacy is True
    assert tab._motion_legacy is True
    assert tab.night_picker.selected_targets() == ()
    assert tab.motion_picker.selected_targets() == ()
    assert tab.night_legacy_label.isHidden() is False
    assert tab.motion_legacy_label.isHidden() is False
    assert len(tab.night_picker._checks) == 4


# ---------- 9. Roundtrip сохранения ----------


def test_save_then_new_tab_loads_same_explicit_targets(qapp):
    app, _ = make_app(nodes=two_node_nodes())
    tab, _changes, _logs = make_tab(app)

    tab.night_picker._checks[f"mac:{MAC1}"].setChecked(True)
    tab.motion_picker._checks[f"mac:{MAC2}"].setChecked(True)
    assert tab._save() is True
    assert app.config.scenarios.night.targets == (f"mac:{MAC1}",)
    assert app.config.scenarios.motion.targets == (f"mac:{MAC2}",)

    tab2, changes2, logs2 = make_tab(app)

    assert tab2._night_legacy is False
    assert tab2._motion_legacy is False
    assert tab2.night_picker.selected_targets() == (f"mac:{MAC1}",)
    assert tab2.motion_picker.selected_targets() == (f"mac:{MAC2}",)
    assert tab2.night_legacy_label.isHidden() is True
    assert tab2.motion_legacy_label.isHidden() is True
    assert changes2 == []
    assert logs2 == []


# ---------- 10. MainWindow: motion без слотов и невалидное время ----------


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


def test_start_motion_without_slots_logs_last_error(window):
    window.app.slots = []
    window.app.config = replace(
        window.app.config,
        scenarios=replace(
            window.app.config.scenarios,
            motion=MotionScene(targets=(f"mac:{MAC1}",)),
        ),
    )
    window.control.log_view.clear()

    window._start_motion()

    error = window.animations.last_error
    assert "Нет доступных лент" in error
    text = window.control.log_view.toPlainText()
    assert error in text
    assert "Сценарий движения выключен" not in text
    assert window.animations.active is False


def test_night_action_invalid_time_returns_none(window):
    assert window.app.night_action("25:00") is None
    assert window.app.night_action("12:60") is None
