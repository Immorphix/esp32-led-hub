"""Тесты доменного слоя: окно ночного режима и математика лент."""

from datetime import datetime, time

import pytest

pytest.importorskip("vosk")
pytest.importorskip("pyaudio")

import legacy_led_hub as led_hub  # noqa: E402
from ledhub.domain import scenes, strips  # noqa: E402


class FakeDateTime(datetime):
    fixed = datetime(2026, 1, 1, 12, 0)

    @classmethod
    def now(cls, tz=None):
        return cls.fixed


class Getter:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


@pytest.mark.parametrize(
    "moment, start, end",
    [
        (datetime(2026, 1, 1, 23, 30), "23:00", "07:00"),
        (datetime(2026, 1, 1, 3, 0), "23:00", "07:00"),
        (datetime(2026, 1, 1, 12, 0), "23:00", "07:00"),
        (datetime(2026, 1, 1, 7, 0), "23:00", "07:00"),
        (datetime(2026, 1, 1, 23, 0), "23:00", "07:00"),
        (datetime(2026, 1, 1, 10, 0), "08:00", "20:00"),
        (datetime(2026, 1, 1, 21, 0), "08:00", "20:00"),
        (datetime(2026, 1, 1, 12, 0), "bad", "07:00"),
    ],
)
def test_is_night_time_matches_old(moment, start, end, monkeypatch):
    monkeypatch.setattr(led_hub.datetime, "datetime", FakeDateTime)
    FakeDateTime.fixed = moment

    fake = object.__new__(led_hub.LEDHubGUI)
    fake.scn_night_start = Getter(start)
    fake.scn_night_end = Getter(end)

    assert scenes.is_night_time(moment.time(), start, end) == fake.is_night_time()


def test_night_target_prefixes():
    assert scenes.night_target_prefixes(0) == ["1", "2"]
    assert scenes.night_target_prefixes(1) == ["1"]
    assert scenes.night_target_prefixes(2) == ["2"]
    assert scenes.night_target_prefixes(99) == ["1"]


def test_ui_matches_target():
    assert scenes.ui_matches_target(0, 1)
    assert scenes.ui_matches_target(1, 0)
    assert scenes.ui_matches_target(1, 1)
    assert not scenes.ui_matches_target(1, 2)


def test_plan_night_action_keeps_base_color():
    action = scenes.plan_night_action(2, (255, 40, 0), 5)
    assert action.prefixes == ("2",)
    assert action.rgb == (255, 40, 0)
    assert action.bright == 5


def test_strip_state_scaling_and_roundtrip():
    state = strips.StripState(r=255, g=128, b=0, bright=50)
    assert state.scaled() == (127, 64, 0)
    assert state.scaled(100) == (255, 128, 0)
    assert strips.StripState.from_dict(state.to_dict()) == state


def test_strip_state_helpers():
    state = strips.StripState()
    assert state.with_power(False).power is False
    assert state.with_bright(250).bright == 100
    assert state.with_bright(-5).bright == 0
    assert state.with_rgb((1, 2, 3)).rgb == (1, 2, 3)


def test_fade_steps_hits_endpoints():
    steps = list(strips.fade_steps((0, 0, 0), (100, 50, 20), 4))
    assert steps[-1] == (100, 50, 20)
    assert steps[0] == (25, 12, 5)  # round(12.5) -> 12 (банковское округление)
    assert len(steps) == 4


def test_cycle_pair_prefers_second_distinct_color():
    assert strips.cycle_pair([(255, 0, 0), (255, 0, 0), (0, 0, 255)], (1, 1, 1), (2, 2, 2)) == (
        (255, 0, 0),
        (0, 0, 255),
    )
    assert strips.cycle_pair([], (1, 1, 1), (2, 2, 2)) == ((1, 1, 1), (2, 2, 2))
    assert strips.cycle_pair([(5, 5, 5)], (1, 1, 1), (2, 2, 2)) == ((5, 5, 5), (2, 2, 2))
