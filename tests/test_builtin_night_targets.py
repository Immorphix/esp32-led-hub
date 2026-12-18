"""Независимые тесты: цели встроенных сценариев и ночной сценарий по слотам."""

from types import SimpleNamespace

import pytest

from ledhub.app import LedHubApp
from ledhub.config import AppConfig, NightScene, Scenarios
from ledhub.domain import scenes
from ledhub.domain.targets import resolve_targets


class FakeSender:
    def __init__(self) -> None:
        self.commands: list[str] = []

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True


def make_slot(node, strip, mac="", online=False, node_online=True):
    return SimpleNamespace(
        node=node,
        strip=strip,
        mac=mac,
        online=online,
        node_online=node_online,
    )


def node1_nodes(online: bool = True) -> list[dict]:
    """Узел 1 на 4 ленты; стартовое состояние заметно отлично от ночного."""
    return [
        {
            "id": 1,
            "mac": "AA:AA:AA:AA:AA:01",
            "online": online,
            "strips": [
                {
                    "id": strip_id,
                    "ble": True,
                    "bleMac": f"AA:BB:CC:DD:EE:0{strip_id}",
                    "power": False,
                    "bright": 40,
                    "r": 10,
                    "g": 20,
                    "b": 30,
                }
                for strip_id in (1, 2, 3, 4)
            ],
        }
    ]


def node2_nodes(online: bool = False) -> list[dict]:
    """Узел 2 на 2 ленты (по умолчанию offline)."""
    return [
        {
            "id": 2,
            "mac": "AA:AA:AA:AA:AA:02",
            "online": online,
            "strips": [
                {
                    "id": strip_id,
                    "ble": True,
                    "bleMac": f"AA:BB:CC:DD:EE:1{strip_id}",
                    "power": False,
                    "bright": 40,
                    "r": 10,
                    "g": 20,
                    "b": 30,
                }
                for strip_id in (1, 2)
            ],
        }
    ]


def make_app(config: AppConfig | None = None) -> tuple[LedHubApp, FakeSender]:
    sender = FakeSender()
    return LedHubApp(sender, config), sender


def night_config(**kwargs) -> AppConfig:
    kwargs.setdefault("start", "23:00")
    kwargs.setdefault("end", "07:00")
    kwargs.setdefault("color", (1, 2, 3))
    kwargs.setdefault("bright", 7)
    return AppConfig(scenarios=Scenarios(night=NightScene(**kwargs)))


# ---------- 1) resolve_targets ----------


def test_resolve_all_skips_offline_nodes():
    slots = [
        make_slot(1, 1, node_online=True),
        make_slot(1, 2, node_online=False),
        make_slot(2, 1, node_online=True),
        make_slot(3, 1, node_online=False),
    ]
    assert resolve_targets(slots, ("all",)) == [1, 3]
    assert resolve_targets(slots, ("ALL",)) == [1, 3]


def test_resolve_mac_case_insensitive_and_filters():
    slots = [
        make_slot(1, 1, mac="aa:bb:cc:dd:ee:01", node_online=True),
        make_slot(1, 2, mac="aa:bb:cc:dd:ee:02", node_online=False),
        make_slot(1, 3, mac="aa:bb:cc:dd:ee:03", node_online=True),
    ]
    assert resolve_targets(slots, ("mac:AA:BB:CC:DD:EE:01",)) == [1]
    assert resolve_targets(slots, ("MAC:aa:bb:cc:dd:ee:03",)) == [3]
    # offline-узел пропускается, даже если MAC совпал
    assert resolve_targets(slots, ("mac:aa:bb:cc:dd:ee:02",)) == []
    # чужой и битый MAC пропускаются
    assert resolve_targets(slots, ("mac:aa:bb:cc:dd:ee:99", "mac:broken", "mac:", "bogus")) == []


def test_resolve_node_pairs_and_invalid():
    slots = [
        make_slot(1, 1, node_online=True),
        make_slot(1, 2, node_online=True),
        make_slot(2, 2, node_online=False),
        make_slot(3, 4, node_online=True),
    ]
    assert resolve_targets(slots, ("node:1:2",)) == [2]
    assert resolve_targets(slots, ("NODE:3:4",)) == [4]
    # несуществующие/битые/не-str цели пропускаются
    assert resolve_targets(
        slots,
        ("node:1:9", "node:2:2", "node:1", "node:1:2:3", "node:x:1", "bogus", 123, None),
    ) == []


def test_resolve_duplicates_keep_first_occurrence_order():
    slots = [
        make_slot(1, 1, mac="aa:bb:cc:dd:ee:01", node_online=True),
        make_slot(1, 2, mac="aa:bb:cc:dd:ee:02", node_online=True),
    ]
    targets = ("node:1:2", "all", "mac:aa:bb:cc:dd:ee:02", "node:1:2", "all")
    assert resolve_targets(slots, targets) == [2, 1]


def test_resolve_empty_inputs():
    slots = [make_slot(1, 1, node_online=True)]
    assert resolve_targets([], ("all",)) == []
    assert resolve_targets([], ("node:1:1",)) == []
    assert resolve_targets(slots, ()) == []
    assert resolve_targets([], ()) == []


def test_resolve_uses_node_online_not_ble_online():
    # Контракт: резолвер смотрит только на node_online; online (BLE) не важен.
    slots = [
        make_slot(1, 1, mac="aa:bb:cc:dd:ee:01", online=False, node_online=True),
        make_slot(1, 2, mac="aa:bb:cc:dd:ee:02", online=True, node_online=True),
    ]
    assert resolve_targets(slots, ("all",)) == [1, 2]
    assert resolve_targets(slots, ("mac:aa:bb:cc:dd:ee:01",)) == [1]
    assert resolve_targets(slots, ("node:1:1",)) == [1]


# ---------- 2) NightScene с targets через LedHubApp ----------


def test_night_targets_subset_commands_and_state():
    app, sender = make_app(night_config(targets=("node:1:4", "node:1:2")))
    app.update_nodes(node1_nodes())

    action = app.night_action("23:30")
    assert action is not None
    assert action == scenes.NightAction(
        prefixes=(), rgb=(1, 2, 3), bright=7, slots=(4, 2)
    )

    app.apply_night(action)
    assert sender.commands == [
        "node 1 4 on",
        "node 1 4 bri 7",
        "node 1 4 rgb 1 2 3",
        "node 1 2 on",
        "node 1 2 bri 7",
        "node 1 2 rgb 1 2 3",
    ]

    # Выбранные слоты обновились и в slots, и в strips.
    for index in (2, 4):
        slot = app.slots[index - 1]
        assert (slot.power, slot.bright, slot.rgb) == (True, 7, (1, 2, 3))
        state = app.strips[index - 1]
        assert (state.power, state.bright, state.rgb) == (True, 7, (1, 2, 3))
    # Не выбранные слоты не затронуты.
    for index in (1, 3):
        slot = app.slots[index - 1]
        assert (slot.power, slot.bright, slot.rgb) == (False, 40, (10, 20, 30))
        state = app.strips[index - 1]
        assert (state.power, state.bright, state.rgb) == (False, 40, (10, 20, 30))


def test_night_mac_target_selects_real_slot():
    app, sender = make_app(
        night_config(targets=("mac:AA:BB:CC:DD:EE:03",))
    )
    app.update_nodes(node1_nodes())

    action = app.night_action("03:00")
    assert action is not None
    assert action.slots == (3,)
    assert action.prefixes == ()

    app.apply_night(action)
    assert sender.commands == [
        "node 1 3 on",
        "node 1 3 bri 7",
        "node 1 3 rgb 1 2 3",
    ]
    assert app.slots[2].power is True
    assert app.slots[0].power is False
    assert app.slots[1].power is False
    assert app.slots[3].power is False


def test_night_partial_offline_targets_applied_only_online():
    app, sender = make_app(
        night_config(targets=("node:1:1", "node:2:1", "node:1:4"))
    )
    app.update_nodes(node1_nodes(online=True) + node2_nodes(online=False))

    action = app.night_action("01:00")
    assert action is not None
    assert action.slots == (1, 4)  # node 2 offline -> пропущен

    app.apply_night(action)
    assert sender.commands == [
        "node 1 1 on",
        "node 1 1 bri 7",
        "node 1 1 rgb 1 2 3",
        "node 1 4 on",
        "node 1 4 bri 7",
        "node 1 4 rgb 1 2 3",
    ]
    assert app.slots[0].power is True
    assert app.slots[3].power is True
    assert app.slots[4].power is False  # offline slot node 2 1


def test_night_all_offline_or_no_slots_returns_none():
    app, sender = make_app(night_config(targets=("all",)))
    app.update_nodes(node1_nodes(online=False) + node2_nodes(online=False))
    assert app.night_action("23:30") is None
    assert sender.commands == []

    app_no_slots, sender_no_slots = make_app(night_config(targets=("all",)))
    assert app_no_slots.night_action("23:30") is None
    assert sender_no_slots.commands == []

    # Непустые targets без слотов не откатываются на легаси-режим.
    app_empty, sender_empty = make_app(night_config(target=0, targets=("node:1:1",)))
    assert app_empty.night_action("23:30") is None
    assert sender_empty.commands == []


@pytest.mark.parametrize("moment", ["08:00", "12:00", "22:59"])
def test_night_outside_window_returns_none(moment):
    app, sender = make_app(night_config(targets=("node:1:1",)))
    app.update_nodes(node1_nodes())
    assert app.night_action(moment) is None
    assert sender.commands == []


def test_night_disabled_returns_none():
    app, sender = make_app(night_config(enabled=False, targets=("all",)))
    app.update_nodes(node1_nodes())
    assert app.night_action("23:30") is None
    assert sender.commands == []


def test_night_explicit_targets_ignore_global_target_and_target_mac():
    config = AppConfig(
        target=2,
        target_mac="aa:bb:cc:dd:ee:04",
        scenarios=Scenarios(
            night=NightScene(
                target=2,
                targets=("node:1:1", "mac:aa:bb:cc:dd:ee:02"),
                color=(1, 2, 3),
                bright=7,
            )
        ),
    )
    app, sender = make_app(config)
    app.update_nodes(node1_nodes())
    # update_nodes штатно восстановил глобальную цель по target_mac.
    assert app.config.target == 4

    action = app.night_action("23:30")
    assert action is not None
    # Выбор идёт строго по night.targets, а не по глобальной цели/ target_mac.
    assert action.slots == (1, 2)

    app.apply_night(action)
    assert sender.commands == [
        "node 1 1 on",
        "node 1 1 bri 7",
        "node 1 1 rgb 1 2 3",
        "node 1 2 on",
        "node 1 2 bri 7",
        "node 1 2 rgb 1 2 3",
    ]
    # Глобальная цель «Управления» не изменилась.
    assert app.config.target == 4
    assert app.slots[3].power is False


# ---------- 3) Легаси-совместимость ----------


def legacy_commands(prefixes):
    return [
        command
        for prefix in prefixes
        for command in (
            f"{prefix} on",
            f"{prefix} bri 5",
            f"{prefix} rgb 255 40 0",
        )
    ]


def test_legacy_target_both():
    app, sender = make_app(
        AppConfig(scenarios=Scenarios(night=NightScene(target=0)))
    )
    action = app.night_action("23:30")
    assert action is not None
    assert action.prefixes == ("1", "2")
    assert action.slots == ()
    assert action.rgb == (255, 40, 0)
    assert action.bright == 5

    app.apply_night(action)
    assert sender.commands == legacy_commands(("1", "2"))


def test_legacy_target_strip_2():
    app, sender = make_app(
        AppConfig(scenarios=Scenarios(night=NightScene(target=2)))
    )
    action = app.night_action("23:30")
    assert action is not None
    assert action.prefixes == ("2",)
    assert action.slots == ()
    app.apply_night(action)
    assert sender.commands == legacy_commands(("2",))


def test_legacy_default_target_is_strip_1():
    app, sender = make_app(
        AppConfig(scenarios=Scenarios(night=NightScene()))  # target=1 по умолчанию
    )
    action = app.night_action("23:30")
    assert action is not None
    assert action.prefixes == ("1",)
    assert action.slots == ()
    app.apply_night(action)
    assert sender.commands == legacy_commands(("1",))


def test_legacy_old_mapping_without_targets():
    config = AppConfig.from_mapping(
        {
            "scenarios": {
                "night": {
                    "enabled": True,
                    "start": "23:00",
                    "end": "07:00",
                    "target": 0,
                    "color": [255, 40, 0],
                    "bright": 5,
                }
            }
        }
    )
    assert config.scenarios.night.targets == ()
    app, sender = make_app(config)
    action = app.night_action("23:30")
    assert action is not None
    assert action.prefixes == ("1", "2")
    assert action.slots == ()
    app.apply_night(action)
    assert sender.commands == legacy_commands(("1", "2"))


# ---------- 4) plan_night_slots ----------


def test_plan_night_slots_returns_tuple_and_clamps_bright():
    action = scenes.plan_night_slots([4, 2, 1], (1, 2, 3), 150)
    assert action.slots == (4, 2, 1)
    assert isinstance(action.slots, tuple)
    assert all(type(index) is int for index in action.slots)
    assert action.prefixes == ()
    assert action.rgb == (1, 2, 3)
    assert isinstance(action.rgb, tuple)
    assert action.bright == 100

    low = scenes.plan_night_slots([3], (9, 8, 7), -5)
    assert low.slots == (3,)
    assert low.bright == 0

    normal = scenes.plan_night_slots((2, 4), (9, 8, 7), 42)
    assert normal.slots == (2, 4)
    assert normal.bright == 42


# ---------- 5) target + targets в конфиге ----------


def test_config_both_target_and_targets_prefers_targets():
    config = AppConfig.from_mapping(
        {
            "scenarios": {
                "night": {
                    "enabled": True,
                    "start": "23:00",
                    "end": "07:00",
                    "target": 2,
                    "color": [1, 2, 3],
                    "bright": 7,
                    "targets": ["NODE:1:2", "node:1:2", "bogus"],
                }
            }
        }
    )
    assert config.scenarios.night.target == 2
    assert config.scenarios.night.targets == ("node:1:2",)

    app, sender = make_app(config)
    app.update_nodes(node1_nodes())
    action = app.night_action("23:30")
    assert action is not None
    assert action.slots == (2,)  # новый путь, не легаси prefix target=2
    assert action.prefixes == ()

    app.apply_night(action)
    assert sender.commands == [
        "node 1 2 on",
        "node 1 2 bri 7",
        "node 1 2 rgb 1 2 3",
    ]


def test_config_empty_targets_uses_legacy_target():
    config = AppConfig.from_mapping(
        {
            "scenarios": {
                "night": {
                    "enabled": True,
                    "start": "23:00",
                    "end": "07:00",
                    "target": 0,
                    "color": [255, 40, 0],
                    "bright": 5,
                    "targets": [],
                }
            }
        }
    )
    assert config.scenarios.night.targets == ()
    app, sender = make_app(config)
    app.update_nodes(node1_nodes())  # даже при наличии слотов

    action = app.night_action("23:30")
    assert action is not None
    assert action.slots == ()
    assert action.prefixes == ("1", "2")
    app.apply_night(action)
    assert sender.commands == legacy_commands(("1", "2"))
