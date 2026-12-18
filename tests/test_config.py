"""Тесты конфигурации: значения по умолчанию, валидация, round-trip."""

import json

import pytest

from ledhub import config


def test_defaults_match_monolith():
    cfg = config.AppConfig()
    assert cfg.port is None
    assert cfg.baud is None
    assert cfg.target == 0
    assert cfg.strip_names == ["Лента 1", "Лента 2"]
    assert cfg.strip_states[0]["cct"] == 30
    assert cfg.strip_states[1]["power"] is True
    assert cfg.scenarios.motion.s1_color == (255, 0, 0)
    assert cfg.scenarios.night.start == "23:00"
    assert cfg.scenarios.night.bright == 5


def test_round_trip_mapping():
    cfg = config.AppConfig()
    assert config.AppConfig.from_mapping(cfg.to_mapping()) == cfg


def test_mapping_key_order_matches_old_save():
    mapping = config.AppConfig().to_mapping()
    assert list(mapping) == [
        "strip_states",
        "strip_names",
        "ble_names",
        "target",
        "target_mac",
        "port",
        "baud",
        "scenarios",
        "custom_scenarios",
    ]
    assert list(mapping["scenarios"]) == ["motion", "night"]


def test_port_and_baud_validation():
    cfg = config.AppConfig.from_mapping({"port": "  COM3  ", "baud": 921600})
    assert cfg.port == "COM3"
    assert cfg.baud == 921600

    cfg = config.AppConfig.from_mapping({"port": "   ", "baud": 0})
    assert cfg.port is None
    assert cfg.baud is None


def test_target_mac_validation_and_round_trip():
    cfg = config.AppConfig.from_mapping(
        {"target": 2, "target_mac": " AA:BB:CC:DD:EE:01 "}
    )
    assert cfg.target == 2
    assert cfg.target_mac == "aa:bb:cc:dd:ee:01"
    assert cfg.to_mapping()["target_mac"] == "aa:bb:cc:dd:ee:01"

    assert config.AppConfig.from_mapping({"target_mac": "zz"}).target_mac == ""
    assert config.AppConfig.from_mapping({}).target_mac == ""


def test_names_are_cleaned_and_deduplicated():
    cfg = config.AppConfig.from_mapping({"strip_names": ["  Лента 1  ", "Лента 2"]})
    assert cfg.strip_names == ["Лента 1", "Лента 2"]

    cfg = config.AppConfig.from_mapping({"strip_names": ["A", "a"]})
    assert cfg.strip_names == config.DEFAULT_STRIP_NAMES

    cfg = config.AppConfig.from_mapping({"strip_names": ["A", "  "]})
    assert cfg.strip_names == config.DEFAULT_STRIP_NAMES

    cfg = config.AppConfig.from_mapping({"strip_names": ["один"]})
    assert cfg.strip_names == config.DEFAULT_STRIP_NAMES


def test_strip_states_require_two_dicts():
    states = [{"r": 1, "g": 2, "b": 3, "power": False, "bright": 50, "cct": 40}] * 2
    cfg = config.AppConfig.from_mapping({"strip_states": states})
    assert cfg.strip_states == states

    assert config.AppConfig.from_mapping({"strip_states": [{"r": 0}]}).strip_states == config.DEFAULT_STRIP_STATES
    assert config.AppConfig.from_mapping({"strip_states": ["x", "y"]}).strip_states == config.DEFAULT_STRIP_STATES


def test_scenarios_partial_values():
    cfg = config.AppConfig.from_mapping(
        {"scenarios": {"motion": {"total_time": 90, "s1_color": [1, 2, 3]}}}
    )
    assert cfg.scenarios.motion.total_time == 90
    assert cfg.scenarios.motion.s1_color == (1, 2, 3)
    assert cfg.scenarios.motion.s2_fade == 10
    assert cfg.scenarios.night == config.NightScene()


def test_invalid_colors_fall_back():
    cfg = config.AppConfig.from_mapping(
        {"scenarios": {"night": {"color": [1, 2]}, "motion": {"s2_color": ["a", "b", "c"]}}}
    )
    assert cfg.scenarios.night.color == (255, 40, 0)
    assert cfg.scenarios.motion.s2_color == (0, 0, 255)


def test_garbage_numbers_fall_back_to_defaults():
    cfg = config.AppConfig.from_mapping({"target": "мусор", "scenarios": {"night": {"target": None}}})
    assert cfg.target == 0
    assert cfg.scenarios.night.target == 1


def test_load_missing_file(tmp_path):
    assert config.load(tmp_path / "absent.json") == config.AppConfig()


def test_load_corrupted_file(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    assert config.load(path) == config.AppConfig()


def test_save_and_load(tmp_path):
    path = tmp_path / "cfg.json"
    cfg = config.AppConfig(port="COM4", baud=2000000, target=2)
    config.save(cfg, path)
    assert json.loads(path.read_text(encoding="utf-8"))["port"] == "COM4"
    assert "Лента 1" in path.read_text(encoding="utf-8")
    assert config.load(path) == cfg


def test_save_swallows_errors(tmp_path):
    config.save(config.AppConfig(), tmp_path / "no_dir" / "cfg.json")


def test_ble_names_are_cleaned():
    cfg = config.AppConfig.from_mapping(
        {
            "ble_names": {
                " AA:BB:CC:DD:EE:01 ": "  Тест  ",
                "bad": "x",
                "aa:bb:cc:dd:ee:02": "",
            }
        }
    )
    assert cfg.ble_names == {"aa:bb:cc:dd:ee:01": "Тест"}
