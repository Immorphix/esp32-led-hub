"""Offscreen-тесты интеграции пользовательских сценариев в AnimationController.

Проверяется публичный контракт: start_scenario / cancel / start_fade /
start_cycle / start_motion, сигналы changed / progress / finished, команды
через FakeSender и сценарные поля контроллера после cancel. Тики вызываются
вручную через `_tick()`, как в test_qt_animations.py.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from ledhub.app import LedHubApp
from ledhub.config import (
    AppConfig,
    MotionScene,
    ScenarioStep,
    Scenarios,
    UserScenario,
)
from ledhub.ui.qt.animation_controller import AnimationController

RGB = tuple[int, int, int]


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


# ---------- вспомогательные конструкторы ----------


def strip_json(
    strip_id: int,
    *,
    mac: str = "",
    ble: bool = True,
    power: bool = False,
    bright: int = 0,
    rgb: RGB = (0, 0, 0),
) -> dict:
    data = {
        "id": strip_id,
        "ble": ble,
        "power": power,
        "bright": bright,
        "r": rgb[0],
        "g": rgb[1],
        "b": rgb[2],
    }
    if mac:
        data["bleMac"] = mac
    return data


def node_json(node_id: int, strips: list[dict], *, online: bool = True) -> dict:
    return {"id": node_id, "online": online, "strips": strips}


def make_led_app(
    *nodes: dict, config: AppConfig | None = None
) -> tuple[LedHubApp, FakeSender]:
    sender = FakeSender()
    app = LedHubApp(sender, config)
    app.update_nodes(list(nodes))
    return app, sender


def four_slot_app(
    *, online: bool = True, power: bool = False, bright: int = 0, rgb: RGB = (0, 0, 0)
) -> tuple[LedHubApp, FakeSender]:
    """Узел 1 с четырьмя лентами и разными BLE-маками."""
    strips = [
        strip_json(
            strip_id,
            mac=f"aa:bb:cc:dd:ee:0{strip_id}",
            power=power,
            bright=bright,
            rgb=rgb,
        )
        for strip_id in range(1, 5)
    ]
    return make_led_app(node_json(1, strips, online=online))


def mixed_nodes_app() -> tuple[LedHubApp, FakeSender]:
    """Узел 1 онлайн (ленты 1, 2), узел 2 офлайн (ленты 1, 2)."""
    strips_1 = [
        strip_json(1, mac="aa:bb:cc:dd:ee:01"),
        strip_json(2, mac="aa:bb:cc:dd:ee:02"),
    ]
    strips_2 = [
        strip_json(1, mac="aa:bb:cc:dd:ee:03"),
        strip_json(2, mac="aa:bb:cc:dd:ee:04"),
    ]
    return make_led_app(
        node_json(1, strips_1, online=True),
        node_json(2, strips_2, online=False),
    )


def offline_node_app() -> tuple[LedHubApp, FakeSender]:
    strips = [
        strip_json(1, mac="aa:bb:cc:dd:ee:03", power=True, bright=100, rgb=(1, 2, 3)),
        strip_json(2, mac="aa:bb:cc:dd:ee:04", power=True, bright=100, rgb=(4, 5, 6)),
    ]
    return make_led_app(node_json(2, strips, online=False))


def make_scenario(
    *steps: ScenarioStep,
    targets: tuple[str, ...] = ("all",),
    repeat_count: int = 1,
    repeat_forever: bool = False,
    name: str = "Тестовый сценарий",
) -> UserScenario:
    return UserScenario(
        id="scn-test",
        name=name,
        targets=tuple(targets),
        repeat_forever=repeat_forever,
        repeat_count=repeat_count,
        steps=tuple(steps),
    )


def color_step(
    rgb: RGB = (10, 20, 30),
    bright: int = 100,
    duration: float = 1.0,
    transition: float = 0.0,
) -> ScenarioStep:
    return ScenarioStep(
        kind="color",
        rgb=tuple(rgb),
        bright=bright,
        duration_sec=duration,
        transition_sec=transition,
    )


def brightness_step(
    bright: int = 50, duration: float = 1.0, transition: float = 0.0
) -> ScenarioStep:
    return ScenarioStep(
        kind="brightness",
        bright=bright,
        duration_sec=duration,
        transition_sec=transition,
    )


def power_step(
    power: bool = True, duration: float = 1.0, transition: float = 0.0
) -> ScenarioStep:
    return ScenarioStep(
        kind="power",
        power=power,
        duration_sec=duration,
        transition_sec=transition,
    )


def pause_step(duration: float = 1.0) -> ScenarioStep:
    return ScenarioStep(kind="pause", duration_sec=duration)


def connect_spy(controller: AnimationController):
    """Возвращает списки событий progress / finished / changed."""
    progress: list[tuple[int, int, int, int]] = []
    finished: list[str] = []
    changed: list[str] = []
    controller.progress.connect(
        lambda step, count, elapsed, total: progress.append((step, count, elapsed, total))
    )
    controller.finished.connect(finished.append)
    controller.changed.connect(changed.append)
    return progress, finished, changed


def tick_commands(controller: AnimationController, sender: FakeSender) -> list[str]:
    sender.commands.clear()
    controller._tick()
    return list(sender.commands)


def run_until_inactive(controller: AnimationController, limit: int = 500) -> int:
    """Крутит _tick до завершения; возвращает число тиков, включая финальный."""
    ticks = 0
    while controller.active:
        assert ticks < limit, "анимация не завершилась за отведённое число тиков"
        controller._tick()
        ticks += 1
    return ticks


# ---------- 1. Резолв цели all на 4 лентах ----------


def test_all_targets_resolve_all_four_slots(qapp):
    app, sender = four_slot_app(power=False, bright=0, rgb=(0, 0, 0))
    assert [(slot.node, slot.strip) for slot in app.slots] == [
        (1, 1),
        (1, 2),
        (1, 3),
        (1, 4),
    ]
    assert [slot.mac for slot in app.slots] == [
        "aa:bb:cc:dd:ee:01",
        "aa:bb:cc:dd:ee:02",
        "aa:bb:cc:dd:ee:03",
        "aa:bb:cc:dd:ee:04",
    ]

    controller = AnimationController(app)
    progress, finished, changed = connect_spy(controller)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=90, duration=1.0, transition=0.5),
        targets=("all",),
    )

    assert controller.start_scenario(scenario, dry_run=False) is True
    assert controller.last_error == ""
    assert controller.active is True
    assert changed == [f"Сценарий: {scenario.name}"]
    assert sender.commands == []

    controller._tick()
    # Первый тик перехода: on -> rgb -> bri для каждого из 4 слотов.
    assert sender.commands == [
        command
        for strip_id in range(1, 5)
        for command in (
            f"node 1 {strip_id} on",
            f"node 1 {strip_id} rgb 2 4 6",
            f"node 1 {strip_id} bri 18",
        )
    ]
    assert len(sender.commands) == 12
    for strip_id in range(1, 5):
        prefix = f"node 1 {strip_id} "
        assert [c for c in sender.commands if c.startswith(prefix)] == [
            f"{prefix}on",
            f"{prefix}rgb 2 4 6",
            f"{prefix}bri 18",
        ]
    # Адресация конфига не изменилась.
    assert app.config.target == 0
    assert app.config.target_mac == ""
    # Прогресс стартовал.
    assert progress == [(1, 1, 0, 1000), (1, 1, 100, 1000)]
    assert finished == []
    controller.cancel()


# ---------- 2. Конкретные цели, offline-узел, отказ не ломает fade ----------


def _expected_color_commands(prefixes: list[str]) -> list[str]:
    return [
        command
        for prefix in prefixes
        for command in (f"{prefix}on", f"{prefix}rgb 10 20 30", f"{prefix}bri 50")
    ]


@pytest.mark.parametrize(
    ("targets", "expected_prefixes"),
    [
        (("all",), ["node 1 1 ", "node 1 2 "]),
        (("mac:aa:bb:cc:dd:ee:01",), ["node 1 1 "]),
        (("mac:AA:BB:CC:DD:EE:01",), ["node 1 1 "]),
        (("mac:Aa:bB:cC:dD:eE:02",), ["node 1 2 "]),
        (("mac:aa:bb:cc:dd:ee:02",), ["node 1 2 "]),
        (("node:1:1",), ["node 1 1 "]),
        (("node:1:2",), ["node 1 2 "]),
        (
            ("node:1:1", "mac:aa:bb:cc:dd:ee:02"),
            ["node 1 1 ", "node 1 2 "],
        ),
        (("node:1:1", "node:1:1"), ["node 1 1 "]),
        (("mac:aa:bb:cc:dd:ee:02", "node:1:2"), ["node 1 2 "]),
        # offline-узел (node 2) и его mac пропускаются
        (("node:2:1", "node:1:2"), ["node 1 2 "]),
        (("mac:aa:bb:cc:dd:ee:03", "node:1:1"), ["node 1 1 "]),
        (("mac:aa:bb:cc:dd:ee:04", "node:1:1"), ["node 1 1 "]),
        # неизвестные/битые цели пропускаются
        (
            ("bogus", "node:1:9", "mac:00:00:00:00:00:00", "node:1:1:2", "node:1:1"),
            ["node 1 1 "],
        ),
    ],
)
def test_specific_targets_resolve_only_needed_slots(qapp, targets, expected_prefixes):
    app, sender = mixed_nodes_app()
    assert len(app.slots) == 4
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=50, duration=0.1, transition=0.0),
        targets=targets,
    )

    assert controller.start_scenario(scenario, dry_run=False) is True
    assert controller.last_error == ""
    controller._tick()

    assert sender.commands == _expected_color_commands(expected_prefixes)
    controller.cancel()


@pytest.mark.parametrize(
    "targets",
    [
        ("mac:aa:bb:cc:dd:ee:03",),  # mac ленты offline-узла
        ("mac:aa:bb:cc:dd:ee:04",),
        ("node:2:1",),
        ("node:2:2",),
        ("bogus",),
        ("node:1:9",),
        ("mac:11:22:33:44:55:66",),
    ],
)
def test_no_available_targets_returns_false(qapp, targets):
    app, sender = mixed_nodes_app()
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=50, duration=0.1, transition=0.0),
        targets=targets,
    )

    assert controller.start_scenario(scenario, dry_run=False) is False
    assert isinstance(controller.last_error, str) and controller.last_error != ""
    assert controller.active is False
    assert sender.commands == []
    assert controller._scenario_slots == []

    controller._tick()
    assert sender.commands == []
    assert controller.active is False


def test_all_targets_on_offline_node_returns_false(qapp):
    app, sender = offline_node_app()
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=50, duration=0.1, transition=0.0),
        targets=("all",),
    )
    assert controller.start_scenario(scenario, dry_run=False) is False
    assert controller.last_error != ""
    assert controller.active is False
    assert sender.commands == []


def test_scenario_without_slots_fails(qapp):
    app, sender = make_led_app()
    assert app.slots == []
    controller = AnimationController(app)
    scenario = make_scenario(color_step(duration=0.1), targets=("all",))
    assert controller.start_scenario(scenario, dry_run=False) is False
    assert controller.last_error != ""
    assert controller.active is False
    assert sender.commands == []


def test_unavailable_targets_do_not_cancel_running_fade(qapp):
    app, sender = offline_node_app()
    controller = AnimationController(app)
    progress, finished, changed = connect_spy(controller)

    assert controller.start_fade(1, (10, 20, 30), 1.0) is True
    assert controller.active is True
    assert controller._kind == "fade"
    assert sender.commands == ["node 2 1 on", "node 2 1 rgb 10 20 30"]

    for targets in (("all",), ("node:2:1",), ("mac:aa:bb:cc:dd:ee:03",), ("bogus",)):
        scenario = make_scenario(
            color_step(rgb=(1, 2, 3), bright=50, duration=0.1, transition=0.0),
            targets=targets,
        )
        assert controller.start_scenario(scenario, dry_run=False) is False
        assert controller.last_error != ""
        # Запущенный fade не отменён.
        assert controller.active is True
        assert controller._kind == "fade"
        assert finished == []

    # Fade продолжает тикать и слать команды.
    sender.commands.clear()
    controller._tick()
    assert sender.commands == ["node 2 1 bri 90"]
    assert controller.active is True
    assert progress == []
    controller.cancel()


def test_empty_scenario_does_not_cancel_running_fade(qapp):
    app, sender = make_led_app()
    controller = AnimationController(app)
    assert controller.start_fade(1, (10, 20, 30), 1.0) is True
    assert controller.active is True

    assert controller.start_scenario(make_scenario(), dry_run=False) is False
    assert controller.last_error != ""
    assert controller.active is True
    assert controller._kind == "fade"
    controller.cancel()


def test_target_with_uppercase_mac_from_parsed_config(qapp):
    parsed = AppConfig.from_mapping(
        {
            "custom_scenarios": [
                {
                    "id": "from-cfg",
                    "name": "Из конфига",
                    "targets": ["MAC:AA:BB:CC:DD:EE:01"],
                    "steps": [
                        {
                            "kind": "color",
                            "rgb": [10, 20, 30],
                            "bright": 50,
                            "duration_sec": 0.1,
                        }
                    ],
                }
            ]
        }
    )
    scenario = parsed.custom_scenarios[0]
    assert scenario.targets == ("mac:aa:bb:cc:dd:ee:01",)

    app, sender = mixed_nodes_app()
    controller = AnimationController(app)
    assert controller.start_scenario(scenario, dry_run=False) is True
    controller._tick()
    assert sender.commands == [
        "node 1 1 on",
        "node 1 1 rgb 10 20 30",
        "node 1 1 bri 50",
    ]
    controller.cancel()


# ---------- 3. dry_run ----------


def test_dry_run_with_slots_sends_no_commands_but_ticks_and_finishes(qapp):
    app, sender = four_slot_app(power=False, bright=0, rgb=(0, 0, 0))
    controller = AnimationController(app)
    progress, finished, changed = connect_spy(controller)

    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=0.5, transition=0.5),
        targets=("all",),
    )
    assert controller.start_scenario(scenario, dry_run=True) is True
    assert controller.last_error == ""
    assert controller.active is True
    assert sender.commands == []
    assert changed == [f"Сценарий: {scenario.name}"]
    assert progress == [(1, 1, 0, 500)]

    for elapsed in (100, 200, 300, 400, 500):
        controller._tick()
        assert sender.commands == []
        assert progress[-1] == (1, 1, elapsed, 500)
    assert len(progress) == 6
    assert finished == []
    assert controller.active is True

    # Состояния слотов не тронуты.
    for slot in app.slots:
        state = slot.state()
        assert state.power is False
        assert state.bright == 0
        assert state.rgb == (0, 0, 0)

    controller._tick()
    assert finished == ["scenario"]
    assert not controller.active
    assert sender.commands == []


def test_dry_run_without_slots_starts_with_dummy_target(qapp):
    app, sender = make_led_app()
    assert app.slots == []
    controller = AnimationController(app)
    progress, finished, changed = connect_spy(controller)

    scenario = make_scenario(
        color_step(rgb=(1, 2, 3), bright=50, duration=0.3, transition=0.0),
        targets=("node:1:1",),
    )
    assert controller.start_scenario(scenario, dry_run=True) is True
    assert controller.last_error == ""
    assert controller.active is True
    assert controller._scenario_slots == []
    assert sender.commands == []
    assert progress == [(1, 1, 0, 300)]

    for elapsed in (100, 200, 300):
        controller._tick()
        assert sender.commands == []
        assert progress[-1] == (1, 1, elapsed, 300)
    assert len(progress) == 4
    assert finished == []
    assert controller.active is True

    controller._tick()
    assert finished == ["scenario"]
    assert not controller.active
    assert sender.commands == []


# ---------- 4. Автовключение и порядок команд ----------


def test_color_auto_power_on_and_command_order(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=False, bright=0, rgb=(0, 0, 0))],
        )
    )
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(200, 100, 50), bright=80, duration=1.0, transition=0.5),
        targets=("node:1:1",),
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    assert sender.commands == []

    per_tick = [tick_commands(controller, sender) for _ in range(10)]
    assert per_tick == [
        ["node 1 1 on", "node 1 1 rgb 40 20 10", "node 1 1 bri 16"],
        ["node 1 1 rgb 80 40 20", "node 1 1 bri 32"],
        ["node 1 1 rgb 120 60 30", "node 1 1 bri 48"],
        ["node 1 1 rgb 160 80 40", "node 1 1 bri 64"],
        ["node 1 1 rgb 200 100 50", "node 1 1 bri 80"],
        [],
        [],
        [],
        [],
        [],
    ]
    state = app.slot_state(1)
    assert state.power is True
    assert state.bright == 80
    assert state.rgb == (200, 100, 50)

    sender.commands.clear()
    controller._tick()
    assert not controller.active
    assert sender.commands == []


def test_color_on_already_on_strip_skips_power_and_hold_commands(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=10, rgb=(0, 0, 0))],
        )
    )
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(100, 0, 0), bright=50, duration=1.0, transition=0.5),
        targets=("node:1:1",),
    )
    assert controller.start_scenario(scenario, dry_run=False) is True

    per_tick = [tick_commands(controller, sender) for _ in range(10)]
    assert per_tick == [
        ["node 1 1 rgb 20 0 0", "node 1 1 bri 18"],
        ["node 1 1 rgb 40 0 0", "node 1 1 bri 26"],
        ["node 1 1 rgb 60 0 0", "node 1 1 bri 34"],
        ["node 1 1 rgb 80 0 0", "node 1 1 bri 42"],
        ["node 1 1 rgb 100 0 0", "node 1 1 bri 50"],
        [],
        [],
        [],
        [],
        [],
    ]
    all_commands = [command for tick in per_tick for command in tick]
    assert not any(command.endswith(" on") or command.endswith(" off") for command in all_commands)
    assert len(set(all_commands)) == len(all_commands)
    controller.cancel()


# ---------- 5. Power off с переходом ----------


def test_power_off_fade_then_off_without_repeats(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100, rgb=(10, 20, 30))],
        )
    )
    controller = AnimationController(app)
    _, finished, _ = connect_spy(controller)
    scenario = make_scenario(
        power_step(power=False, duration=1.0, transition=0.5),
        targets=("node:1:1",),
    )
    assert controller.start_scenario(scenario, dry_run=False) is True

    per_tick = [tick_commands(controller, sender) for _ in range(10)]
    assert per_tick == [
        ["node 1 1 bri 80"],
        ["node 1 1 bri 60"],
        ["node 1 1 bri 40"],
        ["node 1 1 bri 20"],
        ["node 1 1 bri 0", "node 1 1 off"],
        [],
        [],
        [],
        [],
        [],
    ]
    all_commands = [command for tick in per_tick for command in tick]
    assert not any("rgb" in command or command.endswith(" on") for command in all_commands)
    assert len(set(all_commands)) == len(all_commands)

    state = app.slot_state(1)
    assert state.power is False
    assert state.bright == 0
    assert state.rgb == (10, 20, 30)

    assert controller.active is True
    assert finished == []
    sender.commands.clear()
    controller._tick()
    assert finished == ["scenario"]
    assert not controller.active
    assert sender.commands == []


# ---------- 6. Прогресс и завершение ----------


def test_progress_signal_and_finish(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100)],
        )
    )
    controller = AnimationController(app)
    progress, finished, changed = connect_spy(controller)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=1.0, transition=0.0),
        pause_step(duration=0.5),
        targets=("node:1:1",),
        name="Прогресс-тест",
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    assert changed == ["Сценарий: Прогресс-тест"]
    assert progress == [(1, 2, 0, 1500)]

    for _ in range(15):
        controller._tick()

    assert len(progress) == 16
    assert progress[0] == (1, 2, 0, 1500)
    assert progress[1] == (1, 2, 100, 1500)
    assert progress[10] == (1, 2, 1000, 1500)
    assert progress[11] == (2, 2, 1100, 1500)
    assert progress[15] == (2, 2, 1500, 1500)
    assert [event[2] for event in progress[1:]] == [100 * i for i in range(1, 16)]
    assert [event[0] for event in progress[1:11]] == [1] * 10
    assert [event[0] for event in progress[11:16]] == [2] * 5
    assert all(event[1] == 2 for event in progress)
    assert all(event[3] == 1500 for event in progress)
    assert finished == []
    assert controller.active is True

    # Завершающий тик: finished("scenario"), active False, прогресс не растёт.
    sender.commands.clear()
    controller._tick()
    assert finished == ["scenario"]
    assert not controller.active
    assert len(progress) == 16
    assert sender.commands == []

    # После завершения тики больше ничего не делают.
    controller._tick()
    assert finished == ["scenario"]
    assert len(progress) == 16


def test_progress_total_ms_includes_repeat_count(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100)],
        )
    )
    controller = AnimationController(app)
    progress, finished, _ = connect_spy(controller)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=1.0, transition=0.0),
        pause_step(duration=0.5),
        targets=("node:1:1",),
        repeat_count=2,
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    assert progress == [(1, 2, 0, 3000)]

    ticks = run_until_inactive(controller)
    assert ticks == 31  # 30 результативных + завершающий
    assert finished == ["scenario"]
    assert not controller.active
    assert len(progress) == 31
    assert progress[0] == (1, 2, 0, 3000)
    assert progress[-1] == (2, 2, 3000, 3000)
    assert [event[2] for event in progress[1:]] == [100 * i for i in range(1, 31)]
    assert all(event[3] == 3000 for event in progress)
    assert [event[0] for event in progress[1:11]] == [1] * 10
    assert [event[0] for event in progress[11:16]] == [2] * 5
    assert [event[0] for event in progress[16:26]] == [1] * 10
    assert [event[0] for event in progress[26:31]] == [2] * 5


def test_progress_total_ms_zero_for_repeat_forever(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100)],
        )
    )
    controller = AnimationController(app)
    progress, finished, _ = connect_spy(controller)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=0.5, transition=0.0),
        targets=("node:1:1",),
        repeat_forever=True,
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    assert progress == [(1, 1, 0, 0)]
    for _ in range(3):
        controller._tick()
    assert progress == [
        (1, 1, 0, 0),
        (1, 1, 100, 0),
        (1, 1, 200, 0),
        (1, 1, 300, 0),
    ]
    assert controller.active is True
    assert finished == []
    controller.cancel()


# ---------- 7. Повторы и бесконечный режим ----------


def test_repeat_count_two_doubles_ticks_until_finish(qapp):
    steps = [
        color_step(rgb=(10, 20, 30), bright=80, duration=1.0, transition=0.0),
        pause_step(duration=0.5),
    ]

    def run(repeat_count: int) -> tuple[int, int]:
        app, sender = make_led_app(
            node_json(
                1,
                [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100)],
            )
        )
        controller = AnimationController(app)
        progress, finished, _ = connect_spy(controller)
        scenario = make_scenario(
            *steps, targets=("node:1:1",), repeat_count=repeat_count
        )
        assert controller.start_scenario(scenario, dry_run=False) is True
        ticks = run_until_inactive(controller)
        assert finished == ["scenario"]
        assert not controller.active
        assert controller._timer.isActive() is False
        productive = ticks - 1  # последний тик — StopIteration -> finish
        assert len(progress) - 1 == productive
        return productive, ticks

    single_ticks, single_total = run(1)
    double_ticks, double_total = run(2)
    assert single_ticks == 15
    assert double_ticks == 30
    assert double_ticks == 2 * single_ticks
    assert double_total == 31


def test_repeat_forever_stays_active_until_cancel(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100, rgb=(0, 0, 0))],
        )
    )
    controller = AnimationController(app)
    progress, finished, _ = connect_spy(controller)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=0.5, transition=0.0),
        targets=("node:1:1",),
        repeat_forever=True,
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    for _ in range(12):
        controller._tick()

    assert controller.active is True
    assert controller._timer.isActive() is True
    assert finished == []
    assert len(progress) == 13
    assert controller._scenario_elapsed_ms == 1200

    controller.cancel()
    assert controller.active is False
    assert controller._timer.isActive() is False
    assert controller._scenario_slots == []
    assert controller._scenario_dry_run is False
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 0
    assert controller._scenario_step_count == 0
    assert controller._scenario_state == {}

    # После cancel тики ничего не шлют, прогресс не растёт, finished молчит.
    sender.commands.clear()
    controller._tick()
    assert sender.commands == []
    assert len(progress) == 13
    assert finished == []


# ---------- 8. cancel() сбрасывает сценарные поля ----------


def test_cancel_resets_all_scenario_fields(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100, rgb=(0, 0, 0))],
        )
    )
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=1.0, transition=0.0),
        targets=("node:1:1",),
    )

    assert controller.start_scenario(scenario, dry_run=False) is True
    controller._tick()
    assert controller.active is True
    assert controller._timer.isActive() is True
    assert controller._scenario_slots == [1]
    assert controller._scenario_dry_run is False
    assert controller._scenario_elapsed_ms == 100
    assert controller._scenario_total_ms == 1000
    assert controller._scenario_step_count == 1
    assert controller._scenario_state == {1: ((10, 20, 30), 80, True)}

    controller.cancel()
    assert controller.active is False
    assert controller._timer.isActive() is False
    assert controller._kind == ""
    assert controller._target == 0
    assert controller._scenario_slots == []
    assert controller._scenario_dry_run is False
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 0
    assert controller._scenario_step_count == 0
    assert controller._scenario_state == {}

    # Dry-run тоже выставляет поля, и cancel их сбрасывает.
    assert controller.start_scenario(scenario, dry_run=True) is True
    assert controller._scenario_dry_run is True
    assert controller._scenario_slots == [1]
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 1000
    controller._tick()
    assert controller._scenario_dry_run is True
    assert controller._scenario_elapsed_ms == 100
    controller.cancel()
    assert controller._scenario_slots == []
    assert controller._scenario_dry_run is False
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 0
    assert controller._scenario_step_count == 0
    assert controller._scenario_state == {}


# ---------- 9. Переход между шагами color -> pause -> brightness ----------


def test_step_transition_color_pause_brightness(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100, rgb=(0, 0, 0))],
        )
    )
    controller = AnimationController(app)
    progress, finished, _ = connect_spy(controller)
    scenario = make_scenario(
        color_step(rgb=(255, 0, 0), bright=50, duration=0.3, transition=0.0),
        pause_step(duration=0.2),
        brightness_step(bright=20, duration=0.3, transition=0.3),
        targets=("node:1:1",),
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    assert progress == [(1, 3, 0, 800)]

    per_tick = [tick_commands(controller, sender) for _ in range(8)]
    assert per_tick == [
        ["node 1 1 rgb 255 0 0", "node 1 1 bri 50"],  # color, 1-й тик
        [],  # удержание color
        [],
        [],  # pause
        [],
        ["node 1 1 bri 40"],  # brightness, только bri
        ["node 1 1 bri 30"],
        ["node 1 1 bri 20"],
    ]
    # В pause команд нет, в brightness нет rgb/on/off.
    assert per_tick[3:5] == [[], []]
    for commands in per_tick[5:8]:
        assert commands
        assert all(" bri " in command for command in commands)
        assert all(
            " rgb " not in command
            and not command.endswith(" on")
            and not command.endswith(" off")
            for command in commands
        )
    # Прогресс: шаги 1,1,1,2,2,3,3,3.
    assert [event[0] for event in progress[1:]] == [1, 1, 1, 2, 2, 3, 3, 3]
    assert [event[2] for event in progress[1:]] == [100 * i for i in range(1, 9)]
    assert all(event[1] == 3 and event[3] == 800 for event in progress)
    assert finished == []
    assert controller.active is True

    state = app.slot_state(1)
    assert state.rgb == (255, 0, 0)
    assert state.bright == 20
    assert state.power is True

    sender.commands.clear()
    controller._tick()
    assert finished == ["scenario"]
    assert not controller.active
    assert sender.commands == []


# ---------- 10. Legacy-анимации не сломаны ----------


def test_legacy_fade_still_works(qapp):
    app, sender = make_led_app()
    controller = AnimationController(app)
    assert controller.start_fade(1, (10, 20, 30), 1.0) is True
    assert sender.commands[:2] == ["1 on", "1 rgb 10 20 30"]
    assert controller.active is True
    assert controller._kind == "fade"
    # Сценарные поля не задействованы.
    assert controller._scenario_slots == []
    assert controller._scenario_dry_run is False
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 0
    assert controller._scenario_step_count == 0
    assert controller._scenario_state == {}

    for _ in range(9):
        controller._tick()
    assert sender.commands[-1] == "1 bri 10"
    controller._tick()
    assert sender.commands[-2:] == ["1 bri 0", "1 off"]
    controller._tick()
    assert not controller.active


def test_legacy_cycle_still_works(qapp):
    app, sender = make_led_app()
    controller = AnimationController(app)
    assert controller.start_cycle(0, (255, 0, 0), (0, 0, 255), 1.0) is True
    assert sender.commands[:2] == ["1 on", "2 on"]
    sender.commands.clear()
    controller._tick()
    assert len(sender.commands) == 2
    assert all(" rgb " in command for command in sender.commands)
    assert controller._scenario_slots == []
    controller.cancel()
    sender.commands.clear()
    controller._tick()
    assert sender.commands == []
    assert not controller.active


def test_legacy_motion_still_works(qapp):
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
    app, sender = make_led_app(config=config)
    controller = AnimationController(app)
    assert controller.start_motion() is True
    assert sender.commands[:2] == ["1 on", "2 on"]
    assert controller._kind == "motion"
    assert controller._scenario_slots == []
    sender.commands.clear()
    for _ in range(12):
        controller._tick()
    assert not controller.active
    assert "1 off" in sender.commands
    assert "2 off" in sender.commands


def test_motion_disabled_still_returns_false(qapp):
    config = AppConfig(scenarios=Scenarios(motion=MotionScene(enabled=False)))
    app, _ = make_led_app(config=config)
    controller = AnimationController(app)
    assert controller.start_motion() is False
    assert not controller.active


def test_scenario_and_legacy_animations_replace_each_other(qapp):
    app, sender = make_led_app(
        node_json(
            1,
            [strip_json(1, mac="aa:bb:cc:dd:ee:01", power=True, bright=100)],
        )
    )
    controller = AnimationController(app)
    scenario = make_scenario(
        color_step(rgb=(10, 20, 30), bright=80, duration=2.0, transition=1.0),
        targets=("node:1:1",),
    )
    assert controller.start_scenario(scenario, dry_run=False) is True
    controller._tick()
    assert controller._kind == "scenario"
    assert controller.active is True
    assert controller._scenario_slots == [1]

    # Запуск fade отменяет сценарий и сбрасывает его поля.
    assert controller.start_fade(1, (5, 6, 7), 1.0) is True
    assert controller._kind == "fade"
    assert controller.active is True
    assert controller._scenario_slots == []
    assert controller._scenario_dry_run is False
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 0
    assert controller._scenario_step_count == 0
    assert controller._scenario_state == {}

    # Новый сценарий отменяет fade и стартует с чистого прогресса.
    assert controller.start_scenario(scenario, dry_run=False) is True
    assert controller._kind == "scenario"
    assert controller.active is True
    assert controller._scenario_slots == [1]
    assert controller._scenario_elapsed_ms == 0
    assert controller._scenario_total_ms == 2000
    assert controller._scenario_step_count == 1
    assert len(controller._scenario_state) == 1
    controller.cancel()
    assert not controller.active



