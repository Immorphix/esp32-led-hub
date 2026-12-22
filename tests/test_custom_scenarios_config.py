"""Контракт модели пользовательских сценариев в ledhub/config.py.

Проверяет только публичный интерфейс: config.AppConfig / ScenarioStep /
UserScenario, config.load / config.save, а также LedHubApp.snapshot().
Внутренние helper-ы (разбор шагов, целей, имён) не импортируются напрямую —
их поведение проверяется через AppConfig.from_mapping.
"""

from __future__ import annotations

import json

import pytest

from ledhub import config
from ledhub.app import LedHubApp

DEFAULT_NAME = "Мой сценарий"


class FakeSender:
    """Минимальный sender для LedHubApp."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def send(self, command: str) -> bool:
        self.commands.append(command)
        return True


def step(kind: str = "color", **extra: object) -> dict:
    data: dict = {"kind": kind}
    data.update(extra)
    return data


def scenario(*steps: object, **extra: object) -> dict:
    data: dict = {"steps": list(steps)}
    data.update(extra)
    return data


def parse_scenarios(raw: object) -> list[config.UserScenario]:
    return config.AppConfig.from_mapping({"custom_scenarios": raw}).custom_scenarios


def one_scenario(data: dict) -> config.UserScenario:
    parsed = parse_scenarios([data])
    assert len(parsed) == 1
    return parsed[0]


def rich_mapping() -> dict:
    """Полный валидный конфиг со всеми видами шагов и несколькими целями."""
    return {
        "strip_states": [
            {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
            {"r": 10, "g": 20, "b": 30, "power": False, "bright": 40, "cct": 50},
        ],
        "strip_names": ["Лента 1", "Лента 2"],
        "ble_names": {"aa:bb:cc:dd:ee:ff": "Лента BLE"},
        "target": 1,
        "target_mac": "aa:bb:cc:dd:ee:ff",
        "port": "COM3",
        "baud": 115200,
        "scenarios": {
            "motion": {
                "enabled": False,
                "total_time": 120,
                "target": 1,
                "s1_fade": 7,
                "s1_color": [10, 20, 30],
                "s2_fade": 12,
                "s2_color": [40, 50, 60],
            },
            "night": {
                "enabled": False,
                "start": "22:30",
                "end": "06:15",
                "target": 0,
                "color": [1, 2, 3],
                "bright": 42,
            },
        },
        "custom_scenarios": [
            {
                "id": "scn-color-1",
                "name": "Плавный закат",
                "targets": ["MAC:AA:BB:CC:DD:EE:01", "node:1:2"],
                "repeat_forever": False,
                "repeat_count": 2,
                "steps": [
                    {
                        "kind": "color",
                        "rgb": [255, 120, 10],
                        "bright": 80,
                        "duration_sec": 3.0,
                        "transition_sec": 1.5,
                    },
                    {
                        "kind": "brightness",
                        "bright": 40,
                        "duration_sec": 1.0,
                        "transition_sec": 0.5,
                    },
                    {
                        "kind": "power",
                        "power": False,
                        "duration_sec": 0.5,
                        "transition_sec": 0.0,
                    },
                    {
                        "kind": "pause",
                        "duration_sec": 2.5,
                        "transition_sec": 0.0,
                    },
                    {
                        "kind": "blink",
                        "rgb": [0, 255, 0],
                        "count": 4,
                        "period_sec": 0.5,
                        "transition_sec": 0.0,
                    },
                ],
            },
            {
                "id": "scn_all_2",
                "name": "Все ленты",
                "targets": ["all"],
                "repeat_forever": True,
                "repeat_count": 5,
                "steps": [
                    {
                        "kind": "color",
                        "rgb": [1, 2, 3],
                        "bright": 100,
                        "power": True,
                        "duration_sec": 2.0,
                        "transition_sec": 0.0,
                    }
                ],
            },
        ],
    }


# ---------- 1. Значения по умолчанию и форма mapping ----------


def test_default_custom_scenarios_empty():
    assert config.AppConfig().custom_scenarios == []


def test_mapping_has_custom_scenarios_after_scenarios():
    mapping = config.AppConfig().to_mapping()
    keys = list(mapping)
    assert "custom_scenarios" in keys
    assert keys.index("custom_scenarios") > keys.index("scenarios")
    assert keys.index("custom_scenarios") == len(keys) - 1
    assert mapping["custom_scenarios"] == []
    assert list(mapping["scenarios"]) == ["motion", "night"]


def test_model_defaults_are_stable():
    step_default = config.ScenarioStep()
    assert step_default.kind == "color"
    assert step_default.rgb == (255, 190, 110)
    assert step_default.bright == 100
    assert step_default.power is True
    assert step_default.duration_sec == 2.0
    assert step_default.transition_sec == 0.0
    assert step_default.count == 3
    assert step_default.period_sec == 0.5

    scenario_default = config.UserScenario()
    assert isinstance(scenario_default.id, str) and scenario_default.id
    assert scenario_default.name == DEFAULT_NAME
    assert scenario_default.targets == ("all",)
    assert scenario_default.repeat_forever is False
    assert scenario_default.repeat_count == 1
    assert scenario_default.steps == ()


# ---------- 2. Round-trip со всеми видами шагов и целями ----------


def test_round_trip_with_all_step_kinds_and_targets():
    cfg = config.AppConfig.from_mapping(rich_mapping())

    # Разные от дефолтных поля сохранились, сценарии разобраны.
    assert cfg.port == "COM3"
    assert cfg.baud == 115200
    assert cfg.target == 1
    assert cfg.target_mac == "aa:bb:cc:dd:ee:ff"
    assert cfg.scenarios.motion.enabled is False
    assert cfg.scenarios.motion.total_time == 120
    assert cfg.scenarios.motion.s1_color == (10, 20, 30)
    assert cfg.scenarios.night.enabled is False
    assert cfg.scenarios.night.start == "22:30"
    assert cfg.scenarios.night.end == "06:15"
    assert cfg.scenarios.night.bright == 42
    assert len(cfg.custom_scenarios) == 2

    first = cfg.custom_scenarios[0]
    assert first.id == "scn-color-1"
    assert first.name == "Плавный закат"
    assert first.targets == ("mac:aa:bb:cc:dd:ee:01", "node:1:2")
    assert first.repeat_forever is False
    assert first.repeat_count == 2
    assert [s.kind for s in first.steps] == [
        "color",
        "brightness",
        "power",
        "pause",
        "blink",
    ]

    color_step, bright_step, power_step, pause_step, blink_step = first.steps
    assert color_step == config.ScenarioStep(
        kind="color",
        rgb=(255, 120, 10),
        bright=80,
        power=True,
        duration_sec=3.0,
        transition_sec=1.5,
        count=3,
        period_sec=0.5,
    )
    assert bright_step.kind == "brightness"
    assert bright_step.bright == 40
    assert bright_step.duration_sec == 1.0
    assert bright_step.transition_sec == 0.5
    assert power_step.kind == "power"
    assert power_step.power is False
    assert power_step.duration_sec == 0.5
    assert power_step.transition_sec == 0.0
    assert pause_step.kind == "pause"
    assert pause_step.duration_sec == 2.5
    assert pause_step.transition_sec == 0.0
    assert blink_step.kind == "blink"
    assert blink_step.rgb == (0, 255, 0)
    assert blink_step.count == 4
    assert blink_step.period_sec == 0.5
    assert blink_step.duration_sec == 2.0  # count * period_sec
    assert blink_step.transition_sec == 0.0

    second = cfg.custom_scenarios[1]
    assert second.id == "scn_all_2"
    assert second.name == "Все ленты"
    assert second.targets == ("all",)
    assert second.repeat_forever is True
    assert second.repeat_count == 5
    assert len(second.steps) == 1

    mapping = cfg.to_mapping()
    assert mapping["custom_scenarios"][0]["targets"] == [
        "mac:aa:bb:cc:dd:ee:01",
        "node:1:2",
    ]
    assert mapping["custom_scenarios"][1]["targets"] == ["all"]

    assert config.AppConfig.from_mapping(mapping) == cfg

    # Через JSON (как на диске) тоже без потерь.
    json_round_trip = config.AppConfig.from_mapping(
        json.loads(json.dumps(mapping, ensure_ascii=False))
    )
    assert json_round_trip == cfg


# ---------- 3. Старые конфиги и мусорные типы ----------


def test_old_config_without_custom_scenarios_key():
    raw = rich_mapping()
    del raw["custom_scenarios"]
    cfg = config.AppConfig.from_mapping(raw)
    assert cfg.custom_scenarios == []
    # Существующие автоматические сценарии не страдают.
    assert cfg.scenarios.motion.enabled is False
    assert cfg.scenarios.motion.total_time == 120
    assert cfg.scenarios.motion.target == 1
    assert cfg.scenarios.motion.s1_fade == 7
    assert cfg.scenarios.motion.s2_fade == 12
    assert cfg.scenarios.night.enabled is False
    assert cfg.scenarios.night.target == 0
    assert cfg.scenarios.night.color == (1, 2, 3)
    assert cfg.scenarios.night.bright == 42
    assert cfg.to_mapping()["custom_scenarios"] == []


def test_empty_mapping_gives_default_scenarios():
    cfg = config.AppConfig.from_mapping({})
    assert cfg.custom_scenarios == []
    assert cfg.scenarios == config.Scenarios()
    assert list(cfg.to_mapping()["scenarios"]) == ["motion", "night"]


@pytest.mark.parametrize(
    "raw",
    [
        "custom_scenarios",
        123,
        4.5,
        True,
        None,
        {"id": "a", "steps": [{"kind": "color"}]},
        ["not-a-dict", 42, None, ["color"]],
    ],
)
def test_garbage_custom_scenarios_types_give_empty_list(raw):
    assert parse_scenarios(raw) == []


# ---------- 4. Валидация шагов ----------


def test_unknown_kind_and_non_dict_steps_are_dropped():
    parsed = one_scenario(
        scenario(
            step("color"),
            step("unknown"),
            "color",
            42,
            None,
            ["color"],
            step("blink"),
        )
    )
    assert [s.kind for s in parsed.steps] == ["color", "blink"]


def test_non_mapping_step_values_inside_list_dropped():
    parsed = one_scenario(scenario({"kind": "pause"}, {"kind": None}, {}, {"no_kind": 1}))
    assert [s.kind for s in parsed.steps] == ["pause"]


def test_scenario_without_valid_steps_is_dropped():
    raw = [
        scenario(name="Пустой"),
        scenario(step("bogus"), "color", None, 7, name="Только мусор"),
        {"name": "Без списка шагов", "steps": "not-a-list"},
        {"name": "Шаги-словарь", "steps": {"kind": "color"}},
        "not-a-scenario",
        123,
        None,
        scenario(step("pause"), id="good"),
    ]
    parsed = parse_scenarios(raw)
    assert len(parsed) == 1
    assert parsed[0].id == "good"


def test_steps_limited_to_32():
    parsed = one_scenario(scenario(*[step("color", duration_sec=1.0)] * 40))
    assert len(parsed.steps) == config.MAX_SCENARIO_STEPS == 32

    exactly = one_scenario(scenario(*[step("color", duration_sec=1.0)] * 32))
    assert len(exactly.steps) == 32


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, 0.1),
        (-5, 0.1),
        (0.04, 0.1),
        (0.1, 0.1),
        (1.24, 1.2),
        (1.26, 1.3),
        (2.0, 2.0),
        (599.9, 599.9),
        (600, 600.0),
        (600.0, 600.0),
        (1000, 600.0),
        ("abc", 2.0),
        (None, 2.0),
        ([], 2.0),
        ({}, 2.0),
        (float("nan"), 2.0),
        (float("inf"), 2.0),
        (float("-inf"), 2.0),
    ],
)
def test_duration_clamped_and_rounded(value, expected):
    parsed = one_scenario(scenario(step("color", duration_sec=value)))
    assert parsed.steps[0].duration_sec == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-10, 0),
        (-1, 0),
        (0, 0),
        (1, 1),
        (50, 50),
        (99, 99),
        (100, 100),
        (101, 100),
        (999, 100),
        ("abc", 100),
        (None, 100),
        ([], 100),
        (42.7, 42),
    ],
)
def test_bright_clamped(value, expected):
    parsed = one_scenario(scenario(step("brightness", bright=value)))
    assert parsed.steps[0].bright == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-0.5, 0.0),
        (0.0, 0.0),
        (0.5, 0.5),
        (1.5, 1.5),
        (2.0, 2.0),
        (2.5, 2.0),  # clamped to duration
        (99.0, 2.0),
        ("abc", 0.0),
        (None, 0.0),
        (float("nan"), 0.0),
        (float("inf"), 0.0),
    ],
)
def test_transition_clamped_to_duration(value, expected):
    parsed = one_scenario(
        scenario(step("color", duration_sec=2.0, transition_sec=value))
    )
    assert parsed.steps[0].duration_sec == 2.0
    assert parsed.steps[0].transition_sec == expected


def test_transition_clamped_to_custom_duration():
    parsed = one_scenario(scenario(step("color", duration_sec=5.0, transition_sec=99.0)))
    assert parsed.steps[0].duration_sec == 5.0
    assert parsed.steps[0].transition_sec == 5.0

    parsed = one_scenario(scenario(step("color", duration_sec=0.1, transition_sec=1.0)))
    assert parsed.steps[0].duration_sec == 0.1
    assert parsed.steps[0].transition_sec == 0.1


def test_pause_and_blink_transition_is_zero():
    parsed = one_scenario(
        scenario(
            step("pause", duration_sec=4.0, transition_sec=2.0),
            step("blink", count=4, period_sec=0.5, transition_sec=1.5),
        )
    )
    assert parsed.steps[0].kind == "pause"
    assert parsed.steps[0].duration_sec == 4.0
    assert parsed.steps[0].transition_sec == 0.0
    assert parsed.steps[1].kind == "blink"
    assert parsed.steps[1].duration_sec == 2.0
    assert parsed.steps[1].transition_sec == 0.0


@pytest.mark.parametrize(
    ("count", "period", "expected_duration"),
    [
        (1, 0.1, 0.1),
        (4, 0.5, 2.0),
        (3, 0.5, 1.5),
        (20, 10.0, 200.0),
        (0, 0.5, 0.5),  # count -> 1
        (-3, 0.5, 0.5),  # count -> 1
        (99, 10.0, 200.0),  # count -> 20
        ("abc", 0.5, 1.5),  # count -> default 3
        (None, 0.5, 1.5),  # count -> default 3
        (4, 0, 0.4),  # period -> 0.1
        (4, -2, 0.4),  # period -> 0.1
        (3, 50, 30.0),  # period -> 10.0
        (3, "abc", 1.5),  # period -> default 0.5
        (3, float("nan"), 1.5),  # period -> default 0.5
        (3, float("inf"), 1.5),  # period -> default 0.5
        (3, 0.34, 0.9),  # period rounds to 0.3
        (4, 0.26, 1.2),  # period rounds to 0.3
    ],
)
def test_blink_duration_is_count_times_period(count, period, expected_duration):
    parsed = one_scenario(
        scenario(step("blink", count=count, period_sec=period, duration_sec=99.0))
    )
    blink = parsed.steps[0]
    assert blink.kind == "blink"
    assert blink.duration_sec == expected_duration
    assert blink.transition_sec == 0.0
    assert 1 <= blink.count <= 20
    assert 0.1 <= blink.period_sec <= 10.0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, 0.1),
        (-1, 0.1),
        (0.1, 0.1),
        (0.5, 0.5),
        (2.36, 2.4),
        (10, 10.0),
        (10.1, 10.0),
        (99, 10.0),
        ("abc", 0.5),
        (None, 0.5),
        (float("nan"), 0.5),
        (float("inf"), 0.5),
        (float("-inf"), 0.5),
    ],
)
def test_period_clamped_and_rounded(value, expected):
    parsed = one_scenario(scenario(step("blink", count=2, period_sec=value)))
    assert parsed.steps[0].period_sec == expected


def test_rgb_power_count_parsed_for_steps():
    parsed = one_scenario(
        scenario(
            step("color", rgb=(12, 34, 56), power=False, bright=10),
            step("power", rgb=[1, 2, 3], power=False),
            step("color", rgb=[1, 2]),  # невалидный цвет -> дефолт
            step("color", rgb="red"),  # невалидный цвет -> дефолт
            step("power", power=0),  # не bool -> дефолт True
            step("power", power="false"),  # не bool -> дефолт True
            step("blink", count=2.9),  # int(...) -> 2
        )
    )
    color, power, bad_len, bad_str, power_zero, power_str, blink = parsed.steps
    assert color.rgb == (12, 34, 56)
    assert color.power is False
    assert color.bright == 10
    assert power.rgb == (1, 2, 3)
    assert power.power is False
    assert bad_len.rgb == config.ScenarioStep().rgb
    assert bad_str.rgb == config.ScenarioStep().rgb
    assert power_zero.power is True
    assert power_str.power is True
    assert blink.count == 2


# ---------- 5. Валидация сценария ----------


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("", DEFAULT_NAME),
        ("   ", DEFAULT_NAME),
        (" \t\n ", DEFAULT_NAME),
        (None, DEFAULT_NAME),
        (123, DEFAULT_NAME),
        (["Имя"], DEFAULT_NAME),
        ("  Привет   мир  ", "Привет мир"),
        ("Сценарий   с\tтабами", "Сценарий с табами"),
        ("A" * 40, "A" * 32),
        ("ё" * 35, "ё" * 32),
        ("  " + "B" * 40 + "  ", "B" * 32),
    ],
)
def test_name_normalized(raw_name, expected):
    parsed = one_scenario(scenario(step("color"), name=raw_name))
    assert parsed.name == expected


def test_long_name_with_spaces_collapsed_then_truncated():
    parsed = one_scenario(scenario(step("color"), name="слово " * 20))
    assert parsed.name == ("слово " * 20)[:32]
    assert len(parsed.name) == 32


def test_valid_id_is_kept():
    for good_id in ("abc", "Scn-1_2", "x" * 64, "  spaced-id  "):
        parsed = one_scenario(scenario(step("color"), id=good_id))
        assert parsed.id == good_id.strip()


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "   ",
        "bad id",
        "id/with/slash",
        "id.with.dot",
        "id!",
        "x" * 65,
        123,
        None,
        ["id"],
    ],
)
def test_invalid_id_replaced_by_nonempty_valid_id(bad_id):
    raw = [scenario(step("color"), id=bad_id)]
    first = config.AppConfig.from_mapping({"custom_scenarios": raw})
    assert len(first.custom_scenarios) == 1
    new_id = first.custom_scenarios[0].id
    assert isinstance(new_id, str) and new_id
    if isinstance(bad_id, str):
        assert new_id != bad_id
        assert new_id != bad_id.strip()
    else:
        assert new_id != bad_id
    # Новый id стабилен при повторном round-trip, то есть сам по себе валиден.
    second = config.AppConfig.from_mapping(first.to_mapping())
    assert second.custom_scenarios[0].id == new_id


def test_duplicate_ids_replaced_and_unique():
    raw = [
        scenario(step("color"), id="dup", name="Первый"),
        scenario(step("color"), id="dup", name="Второй"),
        scenario(step("color"), id="dup", name="Третий"),
        scenario(step("color"), id="other", name="Четвёртый"),
        scenario(step("color"), name="Без id"),
    ]
    parsed = parse_scenarios(raw)
    assert len(parsed) == 5
    ids = [s.id for s in parsed]
    assert ids[0] == "dup"
    assert ids[3] == "other"
    assert ids[1] != "dup" and ids[2] != "dup"
    assert all(isinstance(i, str) and i for i in ids)
    assert len(set(ids)) == len(ids)
    assert [s.name for s in parsed] == ["Первый", "Второй", "Третий", "Четвёртый", "Без id"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, 1),
        (-5, 1),
        (1, 1),
        (7, 7),
        (999, 999),
        (1000, 999),
        (10**9, 999),
        ("abc", 1),
        (None, 1),
        ([], 1),
        (float("nan"), 1),
    ],
)
def test_repeat_count_clamped(value, expected):
    parsed = one_scenario(scenario(step("color"), repeat_count=value))
    assert parsed.repeat_count == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True),
        (False, False),
        (1, False),
        (0, False),
        ("true", False),
        ("false", False),
        (None, False),
        ([], False),
    ],
)
def test_repeat_forever_only_bool(value, expected):
    parsed = one_scenario(scenario(step("color"), repeat_forever=value))
    assert parsed.repeat_forever is expected


@pytest.mark.parametrize(
    ("raw_targets", "expected"),
    [
        (["all"], ("all",)),
        (["ALL"], ("all",)),
        (["  all  "], ("all",)),
        (["node:1:2"], ("node:1:2",)),
        (["MAC:AA:BB:CC:DD:EE:01"], ("mac:aa:bb:cc:dd:ee:01",)),
        (["  mac:AA:BB:CC:DD:EE:01  "], ("mac:aa:bb:cc:dd:ee:01",)),
        (["node:8:4"], ("node:8:4",)),
        (["node:1:1"], ("node:1:1",)),
        (
            ["mac:aa:bb:cc:dd:ee:01", "node:1:2"],
            ("mac:aa:bb:cc:dd:ee:01", "node:1:2"),
        ),
        # дубликаты (в т.ч. после нормализации) схлопываются
        (["node:1:2", "NODE:1:2", " node:1:2 "], ("node:1:2",)),
        (
            ["MAC:AA:BB:CC:DD:EE:01", "mac:aa:bb:cc:dd:ee:01", "node:2:3"],
            ("mac:aa:bb:cc:dd:ee:01", "node:2:3"),
        ),
        # наличие "all" сворачивает всё в ("all",)
        (["node:1:2", "all"], ("all",)),
        (["all", "mac:aa:bb:cc:dd:ee:01"], ("all",)),
        (["node:1:2", "ALL", "mac:aa:bb:cc:dd:ee:01"], ("all",)),
        # невалидные отбрасываются
        (["bogus", "node:1:2"], ("node:1:2",)),
        (["mac:12:34", "node:1:2"], ("node:1:2",)),
        (["mac:aa-bb-cc-dd-ee-01", "all"], ("all",)),
        (["mac:aa:bb:cc:dd:ee:0g", "node:1:2"], ("node:1:2",)),
        (["node:0:1", "node:9:1", "node:1:0", "node:1:5", "node:a:b", "node:1:2:3"], ("all",)),
        (["node:1:2", 42, None, ["node:2:1"]], ("node:1:2",)),
        # пустой/невалидный список -> all
        ([], ("all",)),
        (None, ("all",)),
        ("node:1:2", ("all",)),
        ({"0": "node:1:2"}, ("all",)),
        (42, ("all",)),
    ],
)
def test_targets_validation(raw_targets, expected):
    parsed = one_scenario(scenario(step("color"), targets=raw_targets))
    assert parsed.targets == expected


def test_targets_limited_to_8():
    all_nodes = [f"node:{node}:{strip}" for node in (1, 2, 3) for strip in (1, 2, 3, 4)]
    assert len(all_nodes) == 12
    parsed = one_scenario(scenario(step("color"), targets=all_nodes))
    assert parsed.targets == tuple(all_nodes[:8])
    assert len(parsed.targets) == config.MAX_SCENARIO_TARGETS == 8


def test_targets_limit_counts_only_valid():
    raw_targets = ["bogus", "mac:bad", *[f"node:{n}:{s}" for n in (1, 2, 3) for s in (1, 2, 3, 4)]]
    parsed = one_scenario(scenario(step("color"), targets=raw_targets))
    assert len(parsed.targets) == 8
    assert parsed.targets[0] == "node:1:1"


def test_custom_scenarios_limited_to_50():
    raw = [
        scenario(step("color"), id=f"scn-{i}", name=f"Сценарий {i}")
        for i in range(60)
    ]
    parsed = parse_scenarios(raw)
    assert len(parsed) == config.MAX_CUSTOM_SCENARIOS == 50
    assert [s.id for s in parsed] == [f"scn-{i}" for i in range(50)]


def test_full_mapping_round_trip_after_garbage_cleaning_is_stable():
    raw = {
        "strip_states": [
            {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
            {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
        ],
        "custom_scenarios": [
            scenario(
                step("color", duration_sec=-5, transition_sec=99, bright=500),
                step("bogus"),
                step("pause", transition_sec=5),
                id="bad id",
                name="  ",
                targets=["bad", "node:1:2", "NODE:1:2"],
                repeat_count=0,
                repeat_forever="yes",
            ),
            scenario(step("nope"), id="x"),
            scenario(step("blink", count=99, period_sec=99), id="blink-1"),
        ],
    }
    first = config.AppConfig.from_mapping(raw)
    assert len(first.custom_scenarios) == 2
    second = config.AppConfig.from_mapping(first.to_mapping())
    assert second == first
    assert second.custom_scenarios == first.custom_scenarios
    cleaned = first.custom_scenarios[0]
    assert cleaned.name == DEFAULT_NAME
    assert cleaned.targets == ("node:1:2",)
    assert cleaned.repeat_count == 1
    assert cleaned.repeat_forever is False
    assert [s.kind for s in cleaned.steps] == ["color", "pause"]
    assert cleaned.steps[0].duration_sec == 0.1
    assert cleaned.steps[0].transition_sec == 0.1
    assert cleaned.steps[0].bright == 100
    assert cleaned.steps[1].transition_sec == 0.0
    blink = first.custom_scenarios[1]
    assert blink.id == "blink-1"
    assert len(blink.steps) == 1
    assert blink.steps[0].duration_sec == 200.0


# ---------- 6. LedHubApp.snapshot ----------


def test_snapshot_keeps_custom_scenarios():
    cfg = config.AppConfig.from_mapping(rich_mapping())
    app = LedHubApp(FakeSender(), cfg)
    snapshot = app.snapshot()
    assert snapshot.custom_scenarios == cfg.custom_scenarios
    assert len(snapshot.custom_scenarios) == 2
    assert snapshot.to_mapping()["custom_scenarios"] == cfg.to_mapping()["custom_scenarios"]


def test_snapshot_default_config_has_empty_custom_scenarios():
    app = LedHubApp(FakeSender())
    snapshot = app.snapshot()
    assert snapshot.custom_scenarios == []
    assert snapshot.to_mapping()["custom_scenarios"] == []


def test_snapshot_reflects_live_strip_state_but_keeps_scenarios():
    sender = FakeSender()
    cfg = config.AppConfig.from_mapping(rich_mapping())
    app = LedHubApp(sender, cfg)
    app.set_power(1, False)
    app.set_brightness(1, 25)
    snapshot = app.snapshot()
    assert snapshot.strip_states[0]["power"] is False
    assert snapshot.strip_states[0]["bright"] == 25
    assert snapshot.custom_scenarios == cfg.custom_scenarios
    assert snapshot.to_mapping()["custom_scenarios"] == cfg.to_mapping()["custom_scenarios"]


# ---------- 7. config.save / config.load ----------


def test_save_load_round_trip_custom_scenarios(tmp_path):
    cfg = config.AppConfig.from_mapping(rich_mapping())
    path = tmp_path / "led_hub_config.json"

    config.save(cfg, path)
    loaded = config.load(path)

    assert loaded == cfg
    assert loaded.custom_scenarios == cfg.custom_scenarios
    assert loaded.custom_scenarios[0].targets == ("mac:aa:bb:cc:dd:ee:01", "node:1:2")
    assert [s.kind for s in loaded.custom_scenarios[0].steps] == [
        "color",
        "brightness",
        "power",
        "pause",
        "blink",
    ]

    # Повторное сохранение загруженного конфига идентично по JSON.
    path2 = tmp_path / "second.json"
    config.save(loaded, path2)
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(
        path2.read_text(encoding="utf-8")
    )


def test_save_load_default_config(tmp_path):
    cfg = config.AppConfig()
    path = tmp_path / "default.json"
    config.save(cfg, path)
    loaded = config.load(path)
    assert loaded == cfg
    assert loaded.custom_scenarios == []


def test_load_missing_file_returns_defaults(tmp_path):
    cfg = config.load(tmp_path / "does_not_exist.json")
    assert cfg == config.AppConfig()
    assert cfg.custom_scenarios == []


def test_load_broken_json_returns_defaults(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not valid json", encoding="utf-8")
    cfg = config.load(path)
    assert cfg == config.AppConfig()
    assert cfg.custom_scenarios == []


def test_load_corrupt_json_recovers_from_backup(tmp_path):
    cfg = config.AppConfig(port="COM7", baud=921600)
    path = tmp_path / "config.json"
    path.write_text("{not valid json", encoding="utf-8")
    backup = tmp_path / "config.json.bak"
    backup.write_text(json.dumps(cfg.to_mapping(), ensure_ascii=False), encoding="utf-8")

    loaded = config.load(path)

    assert loaded == cfg
    assert loaded.port == "COM7"


def test_save_creates_backup_and_keeps_previous_version(tmp_path):
    path = tmp_path / "config.json"
    first = config.AppConfig(port="COM5", baud=115200)
    second = config.AppConfig(port="COM7", baud=921600)

    config.save(first, path)
    config.save(second, path)

    assert config.load(path) == second
    backup = tmp_path / "config.json.bak"
    assert json.loads(backup.read_text(encoding="utf-8")) == first.to_mapping()
    assert not list(tmp_path.glob("*.tmp"))


def test_save_failure_keeps_existing_config(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    first = config.AppConfig(port="COM5", baud=115200)
    second = config.AppConfig(port="COM7", baud=921600)
    config.save(first, path)

    def fail_replace(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(config.os, "replace", fail_replace)
    config.save(second, path)

    assert config.load(path) == first
    assert not list(tmp_path.glob("*.tmp"))


def test_load_old_json_file_without_custom_scenarios(tmp_path):
    raw = rich_mapping()
    del raw["custom_scenarios"]
    path = tmp_path / "old_config.json"
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    cfg = config.load(path)
    assert cfg.custom_scenarios == []
    assert cfg.port == "COM3"
    assert cfg.scenarios.motion.total_time == 120
    assert cfg.scenarios.night.bright == 42


def test_load_json_with_garbage_custom_scenarios(tmp_path):
    path = tmp_path / "garbage.json"
    path.write_text(
        json.dumps({"custom_scenarios": "nope", "scenarios": {"motion": {"total_time": 60}}}),
        encoding="utf-8",
    )
    cfg = config.load(path)
    assert cfg.custom_scenarios == []
    assert cfg.scenarios.motion.total_time == 60
