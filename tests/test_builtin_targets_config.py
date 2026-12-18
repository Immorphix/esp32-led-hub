"""Тесты targets встроенных сценариев (Motion/Night) и совместимости с легаси-конфигом."""

import pytest

from ledhub import config
from ledhub.config import (
    AppConfig,
    MAX_BUILTIN_TARGETS,
    MAX_SCENARIO_TARGETS,
    MotionScene,
    NightScene,
    Scenarios,
)


MAC_PREFIX = "mac:00:00:00:00:00:"


def _macs(count: int) -> list[str]:
    return [f"{MAC_PREFIX}{i:02x}" for i in range(1, count + 1)]


def test_builtin_scene_default_targets_are_empty():
    assert NightScene().targets == ()
    assert MotionScene().targets == ()


def test_legacy_scene_field_defaults_unchanged():
    motion = MotionScene()
    assert motion.enabled is True
    assert motion.total_time == 60
    assert motion.target == 0
    assert motion.s1_fade == 5
    assert motion.s1_color == (255, 0, 0)
    assert motion.s2_fade == 10
    assert motion.s2_color == (0, 0, 255)

    night = NightScene()
    assert night.enabled is True
    assert night.start == "23:00"
    assert night.end == "07:00"
    assert night.target == 1
    assert night.color == (255, 40, 0)
    assert night.bright == 5

    scenarios = Scenarios()
    assert scenarios.motion == MotionScene()
    assert scenarios.night == NightScene()


def test_old_scene_constructors_keep_targets_empty():
    night = NightScene(target=2)
    assert night.target == 2
    assert night.targets == ()

    motion = MotionScene(target=1, s1_fade=7)
    assert motion.target == 1
    assert motion.s1_fade == 7
    assert motion.targets == ()


def test_legacy_config_without_targets_keeps_old_values_and_empty_targets():
    cfg = AppConfig.from_mapping(
        {
            "scenarios": {
                "motion": {"target": 1, "s1_fade": 7, "s2_fade": 12},
                "night": {"target": 2, "bright": 42},
            }
        }
    )

    motion = cfg.scenarios.motion
    assert motion.target == 1
    assert motion.s1_fade == 7
    assert motion.s2_fade == 12
    assert motion.targets == ()

    night = cfg.scenarios.night
    assert night.target == 2
    assert night.bright == 42
    assert night.targets == ()

    mapping = cfg.to_mapping()
    assert mapping["scenarios"]["motion"]["targets"] == []
    assert mapping["scenarios"]["night"]["targets"] == []


def test_round_trip_mapping_with_empty_targets():
    cfg = AppConfig()
    assert cfg.scenarios.motion.targets == ()
    assert cfg.scenarios.night.targets == ()
    assert AppConfig.from_mapping(cfg.to_mapping()) == cfg

    legacy_like = AppConfig.from_mapping(
        {
            "scenarios": {
                "motion": {"target": 1, "s1_fade": 7},
                "night": {"target": 2, "bright": 30},
            }
        }
    )
    assert legacy_like.scenarios.motion.targets == ()
    assert legacy_like.scenarios.night.targets == ()
    assert AppConfig.from_mapping(legacy_like.to_mapping()) == legacy_like


def test_round_trip_mapping_with_nonempty_targets():
    cfg = AppConfig.from_mapping(
        {
            "scenarios": {
                "motion": {"target": 1, "targets": ["mac:AA:BB:CC:DD:EE:01", "node:1:2"]},
                "night": {"target": 2, "targets": ["node:2:3"]},
            }
        }
    )
    assert cfg.scenarios.motion.targets == ("mac:aa:bb:cc:dd:ee:01", "node:1:2")
    assert cfg.scenarios.night.targets == ("node:2:3",)
    assert AppConfig.from_mapping(cfg.to_mapping()) == cfg


def test_mapping_writes_targets_at_end_and_keeps_old_keys():
    mapping = AppConfig().to_mapping()
    assert list(mapping["scenarios"]) == ["motion", "night"]

    motion = mapping["scenarios"]["motion"]
    assert list(motion) == [
        "enabled",
        "total_time",
        "target",
        "s1_fade",
        "s1_color",
        "s2_fade",
        "s2_color",
        "targets",
    ]
    assert motion["target"] == 0
    assert motion["s1_fade"] == 5
    assert motion["s1_color"] == [255, 0, 0]
    assert motion["s2_fade"] == 10
    assert motion["s2_color"] == [0, 0, 255]
    assert motion["targets"] == []

    night = mapping["scenarios"]["night"]
    assert list(night) == [
        "enabled",
        "start",
        "end",
        "target",
        "color",
        "bright",
        "targets",
    ]
    assert night["target"] == 1
    assert night["color"] == [255, 40, 0]
    assert night["bright"] == 5
    assert night["targets"] == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["all"], ("all",)),
        (["all", "node:1:2"], ("all",)),
        (["node:1:2", "all"], ("all",)),
        (["mac:AA:BB:CC:DD:EE:01"], ("mac:aa:bb:cc:dd:ee:01",)),
        (["mac:aa:bb:cc:dd:ee:01"], ("mac:aa:bb:cc:dd:ee:01",)),
        (["node:1:2", "node:1:3"], ("node:1:2", "node:1:3")),
        (["node:1:1", "node:8:4"], ("node:1:1", "node:8:4")),
        (["node:1:2", " NODE:1:2 "], ("node:1:2",)),
        (
            [" NODE:1:2 ", "MAC:AA:BB:CC:DD:EE:01", "node:1:2"],
            ("node:1:2", "mac:aa:bb:cc:dd:ee:01"),
        ),
        (["bad"], ()),
        (["node:1:9"], ()),
        (["node:9:1"], ()),
        (["node:0:1"], ()),
        (["node:1:0"], ()),
        (["mac:zz"], ()),
        ([123], ()),
        ([None], ()),
        (["bad", "node:1:9", "node:9:1", "mac:zz", 123], ()),
        ([], ()),
        ("all", ()),
        (None, ()),
        ({"all": True}, ()),
    ],
)
def test_scene_targets_parsing(raw, expected):
    assert config._scene_targets_from(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (["all"], ("all",)),
        (["all", "node:1:2"], ("all",)),
        (["node:1:2", "all"], ("all",)),
        (["mac:AA:BB:CC:DD:EE:01"], ("mac:aa:bb:cc:dd:ee:01",)),
        (["node:1:2", "node:1:3"], ("node:1:2", "node:1:3")),
        (["node:1:2", " NODE:1:2 "], ("node:1:2",)),
        (["bad", "node:1:9", "node:9:1", "mac:zz", 123], ()),
        ([], ()),
        ("all", ()),
        (None, ()),
        ({"a": "all"}, ()),
    ],
)
def test_scene_targets_parsed_via_app_config(raw, expected):
    cfg = AppConfig.from_mapping({"scenarios": {"motion": {"targets": raw}}})
    assert cfg.scenarios.motion.targets == expected

    cfg_night = AppConfig.from_mapping({"scenarios": {"night": {"targets": raw}}})
    assert cfg_night.scenarios.night.targets == expected


def test_invalid_targets_do_not_break_legacy_target():
    cfg = AppConfig.from_mapping(
        {
            "scenarios": {
                "motion": {"target": 3, "targets": ["bad", "mac:zz"]},
                "night": {"target": 2, "targets": "all"},
            }
        }
    )
    assert cfg.scenarios.motion.target == 3
    assert cfg.scenarios.motion.targets == ()
    assert cfg.scenarios.night.target == 2
    assert cfg.scenarios.night.targets == ()


def test_builtin_targets_truncated_to_limit():
    macs = _macs(34)
    assert len(macs) > MAX_BUILTIN_TARGETS == 32

    cfg = AppConfig.from_mapping({"scenarios": {"motion": {"targets": macs}}})
    assert len(cfg.scenarios.motion.targets) == MAX_BUILTIN_TARGETS
    assert cfg.scenarios.motion.targets == tuple(macs[:MAX_BUILTIN_TARGETS])

    # Все 32 валидные node-цели (8 узлов * 4 ленты) помещаются целиком.
    nodes = [f"node:{node}:{strip}" for node in range(1, 9) for strip in range(1, 5)]
    assert len(nodes) == MAX_BUILTIN_TARGETS
    cfg_nodes = AppConfig.from_mapping({"scenarios": {"night": {"targets": nodes}}})
    assert cfg_nodes.scenarios.night.targets == tuple(nodes)

    # 33-я цель (после лимита) отбрасывается.
    cfg_extra = AppConfig.from_mapping(
        {"scenarios": {"motion": {"targets": nodes + ["mac:aa:bb:cc:dd:ee:01"]}}}
    )
    assert cfg_extra.scenarios.motion.targets == tuple(nodes)


def test_custom_scenario_target_limit_unchanged():
    macs = _macs(10)
    assert MAX_SCENARIO_TARGETS == 8

    cfg = AppConfig.from_mapping(
        {
            "custom_scenarios": [
                {
                    "id": "custom1",
                    "name": "Мой сценарий",
                    "targets": macs,
                    "steps": [{"kind": "color"}],
                }
            ]
        }
    )
    assert len(cfg.custom_scenarios) == 1
    scenario = cfg.custom_scenarios[0]
    assert len(scenario.targets) == MAX_SCENARIO_TARGETS
    assert scenario.targets == tuple(macs[:MAX_SCENARIO_TARGETS])
    assert AppConfig.from_mapping(cfg.to_mapping()) == cfg


def test_motion_and_night_targets_are_independent_in_mapping():
    cfg = AppConfig.from_mapping(
        {
            "scenarios": {
                "motion": {"targets": ["mac:AA:BB:CC:DD:EE:01", "node:1:2"]},
                "night": {"targets": ["node:2:3"]},
            }
        }
    )
    assert cfg.scenarios.motion.targets == ("mac:aa:bb:cc:dd:ee:01", "node:1:2")
    assert cfg.scenarios.night.targets == ("node:2:3",)

    mapping = cfg.to_mapping()
    assert mapping["scenarios"]["motion"]["targets"] == [
        "mac:aa:bb:cc:dd:ee:01",
        "node:1:2",
    ]
    assert mapping["scenarios"]["night"]["targets"] == ["node:2:3"]


def test_only_one_scene_targets_does_not_leak_to_other():
    motion_only = AppConfig.from_mapping(
        {"scenarios": {"motion": {"targets": ["node:1:2"]}}}
    )
    assert motion_only.scenarios.motion.targets == ("node:1:2",)
    assert motion_only.scenarios.night.targets == ()
    assert motion_only.to_mapping()["scenarios"]["night"]["targets"] == []
    assert AppConfig.from_mapping(motion_only.to_mapping()) == motion_only

    night_only = AppConfig.from_mapping(
        {"scenarios": {"night": {"targets": ["node:3:4"]}}}
    )
    assert night_only.scenarios.night.targets == ("node:3:4",)
    assert night_only.scenarios.motion.targets == ()
    assert night_only.to_mapping()["scenarios"]["motion"]["targets"] == []
    assert AppConfig.from_mapping(night_only.to_mapping()) == night_only


def test_both_scenes_with_all_target_are_independent():
    cfg = AppConfig.from_mapping(
        {
            "scenarios": {
                "motion": {"targets": ["all", "node:1:2"]},
                "night": {"targets": ["node:2:3", "all"]},
            }
        }
    )
    assert cfg.scenarios.motion.targets == ("all",)
    assert cfg.scenarios.night.targets == ("all",)
    assert AppConfig.from_mapping(cfg.to_mapping()) == cfg


def test_scenarios_dataclass_keeps_targets_separate():
    motion = MotionScene(targets=("node:1:2",))
    night = NightScene(targets=("node:3:4",))
    scenarios = Scenarios(motion=motion, night=night)
    assert scenarios.motion.targets == ("node:1:2",)
    assert scenarios.night.targets == ("node:3:4",)
