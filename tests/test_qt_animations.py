"""Offscreen-тесты Qt-анимаций и голосового сервиса без железа."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from ledhub.app import LedHubApp
from ledhub.config import AppConfig, MotionScene, Scenarios
from ledhub.ui.qt.animation_controller import AnimationController
from ledhub.ui.qt.voice_service import VoiceService


class FakeSender:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def make_app(config: AppConfig | None = None) -> tuple[LedHubApp, FakeSender]:
    sender = FakeSender()
    return LedHubApp(sender, config), sender


def test_fade_ramps_and_turns_off(qapp):
    app, sender = make_app()
    controller = AnimationController(app)
    assert controller.start_fade(1, (10, 20, 30), 1.0)
    assert sender.commands[:2] == ["1 on", "1 rgb 10 20 30"]
    sender.commands.clear()
    for _ in range(9):
        controller._tick()
    assert sender.commands[-1] == "1 bri 10"
    controller._tick()
    assert sender.commands[-2:] == ["1 bri 0", "1 off"]
    controller._tick()
    assert not controller.active


def test_cycle_sends_colors_until_cancelled(qapp):
    app, sender = make_app()
    controller = AnimationController(app)
    assert controller.start_cycle(0, (255, 0, 0), (0, 0, 255), 1.0)
    assert sender.commands[:2] == ["1 on", "2 on"]
    sender.commands.clear()
    controller._tick()
    assert len(sender.commands) == 2
    assert all(" rgb " in command for command in sender.commands)
    controller.cancel()
    sender.commands.clear()
    controller._tick()
    assert sender.commands == []
    assert not controller.active


def test_motion_scene_ends_with_off(qapp):
    config = AppConfig(
        scenarios=Scenarios(
            motion=MotionScene(
                enabled=True,
                total_time=1,
                target=0,
                s1_fade=0,
                s1_color=(255, 0, 0),
                s2_fade=0,
                s2_color=(0, 0, 255),
            )
        )
    )
    app, sender = make_app(config)
    controller = AnimationController(app)
    assert controller.start_motion()
    assert sender.commands[:2] == ["1 on", "2 on"]
    sender.commands.clear()
    for _ in range(12):
        controller._tick()
    assert not controller.active
    assert "1 off" in sender.commands
    assert "2 off" in sender.commands


def test_motion_disabled_returns_false(qapp):
    config = AppConfig(scenarios=Scenarios(motion=MotionScene(enabled=False)))
    app, _ = make_app(config)
    controller = AnimationController(app)
    assert controller.start_motion() is False
    assert not controller.active


def test_voice_service_missing_model(qapp, tmp_path):
    errors: list[str] = []
    service = VoiceService(lambda text, partial: True, model_path=tmp_path / "missing")
    service.error.connect(errors.append)
    assert service.start() is False
    assert errors and "Модель Vosk" in errors[0]
    assert not service.running


def test_control_tab_voice_buttons(qapp):
    from ledhub.ui.qt.control_tab import ControlTab

    app, _ = make_app()
    tab = ControlTab(app, None, lambda: None, lambda _message: None)
    assert "Включить микрофон" in tab.mic_button.text()
    tab.set_voice_running(True)
    assert "Выключить микрофон" in tab.mic_button.text()
    tab.set_voice_last("включи свет")
    assert "включи свет" in tab.voice_last.text()


def test_fade_works_for_third_strip(qapp):
    app, sender = make_app()
    app.update_nodes(
        [
            {
                "id": 1,
                "online": True,
                "strips": [
                    {"id": i, "ble": False, "bleMac": "00:00:00:00:00:00"}
                    for i in range(1, 5)
                ],
            }
        ]
    )
    controller = AnimationController(app)
    assert controller.start_fade(3, (10, 20, 30), 1.0)
    assert sender.commands[:2] == ["node 1 3 on", "node 1 3 rgb 10 20 30"]
    controller.cancel()