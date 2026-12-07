"""Юнит-тесты чистого разбора голосовых команд."""

import pytest

from ledhub.voice import nlu


def kinds(cmd: nlu.VoiceCommand) -> list[str]:
    return [action.kind for action in cmd.actions]


def test_normalize_text_strips_punctuation_and_yo():
    assert nlu.normalize_text("Красный, Ёлка!") == "красный елка"
    assert nlu.normalize_text("  Включи   СВЕТ  ") == "включи свет"


def test_word_stem_cuts_russian_endings():
    assert nlu.word_stem("коридоре") == "коридор"
    assert nlu.word_stem("спальни") == "спальн"
    assert nlu.word_stem("свет") == "свет"


def test_name_matches_cases():
    assert nlu.name_matches("коридор", "включи в коридоре")
    assert not nlu.name_matches("коридор", "включи в спальне")


def test_colors_in_by_root():
    assert nlu.colors_in("сделай красным") == [("красный", (255, 0, 0))]
    assert nlu.colors_in("теплый свет") == [("тёплый", (255, 190, 110))]
    assert nlu.colors_in("просто фраза") == []


def test_gate_rejects_background_speech():
    assert not nlu.looks_like_voice_command("как дела", ["коридор", "спальня"])
    assert nlu.looks_like_voice_command("включи свет", ["коридор"])
    assert nlu.looks_like_voice_command("коридор", ["коридор"])
    assert not nlu.looks_like_voice_command("включи", ["коридор"], partial=True)
    assert nlu.looks_like_voice_command("включи коридор", ["коридор"], partial=True)


@pytest.mark.parametrize(
    "phrase, expected",
    [
        ("включи свет", ["power_on"]),
        ("выключи", ["power_off"]),
        ("яркость пятьдесят", ["brightness"]),
        ("яркость 40", ["brightness"]),
        ("яркость ноль", ["power_off"]),
        ("включи красный", ["power_on", "color"]),
        ("погаси через десять секунд", ["fade"]),
        ("выключи через десять секунд", ["fade"]),
        ("переливайся", ["cycle"]),
    ],
)
def test_parse_action_kinds(phrase, expected):
    cmd = nlu.parse_command(phrase, ["коридор", "спальня"])
    assert kinds(cmd) == expected


def test_parse_brightness_value():
    cmd = nlu.parse_command("яркость пятьдесят", [])
    assert cmd.actions[0].params["value"] == 50


def test_parse_target_by_name_case():
    cmd = nlu.parse_command("включи в коридоре красным", ["коридор", "спальня"])
    assert cmd.target == 1
    assert kinds(cmd) == ["power_on", "color"]


def test_parse_target_ordinals():
    assert nlu.parse_command("включи первую", []).target == 1
    assert nlu.parse_command("выключи вторую", []).target == 2


def test_parse_both_strips_when_two_names():
    cmd = nlu.parse_command("коридор и спальня красным", ["коридор", "спальня"])
    assert cmd.target == 0
    assert cmd.matched_strips == (1, 2)


def test_parse_fade_duration_with_minutes():
    cmd = nlu.parse_command("погаси через две минуты", [])
    assert cmd.actions[0].params["duration"] == 120


def test_parse_cycle_uses_second_color():
    cmd = nlu.parse_command("переливайся красным и синим", [])
    assert cmd.actions[0].params["c1"] == (255, 0, 0)
    assert cmd.actions[0].params["c2"] == (0, 0, 255)


def test_parse_ignores_background_phrase():
    assert nlu.parse_command("как дела", ["коридор"]).is_empty


@pytest.mark.parametrize(
    "phrase, duration",
    [
        ("затухание через две минуты", 120),
        ("потухни через минуту", 60),
        ("затухни через десять секунд", 10),
    ],
)
def test_gate_accepts_fade_phrases(phrase, duration):
    """Гейт не должен отбрасывать фразы, которые parse_command разбирает как fade."""
    names = ["коридор", "спальня"]
    assert nlu.looks_like_voice_command(phrase, names), phrase
    cmd = nlu.parse_command(phrase, names)
    assert kinds(cmd) == ["fade"], phrase
    assert cmd.actions[0].params["duration"] == duration, phrase
