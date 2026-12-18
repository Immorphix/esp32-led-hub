"""Контракт генератора кадров пользовательских сценариев.

Проверяются только публичные `scenario_frames` / `total_duration` и модель
кадров (ScenarioFrame, Frame). Логика шагов проверяется через наблюдаемые
кадры и перенос состояния между шагами/проходами.
"""

from __future__ import annotations

import itertools

import pytest

from ledhub.config import ScenarioStep, UserScenario
from ledhub.domain.animations import STEPS_PER_SEC, Frame
from ledhub.domain.scenario_player import scenario_frames, total_duration
from ledhub.domain.strips import StripState, lerp_rgb

RGB = tuple[int, int, int]


def make_step(kind: str = "color", **kwargs) -> ScenarioStep:
    return ScenarioStep(kind=kind, **kwargs)


def make_scenario(*steps: ScenarioStep, **kwargs) -> UserScenario:
    kwargs.setdefault("id", "test-scenario")
    kwargs.setdefault("name", "Тестовый сценарий")
    kwargs.setdefault("targets", ("all",))
    kwargs["steps"] = tuple(steps)
    return UserScenario(**kwargs)


def make_state(
    r: int = 255,
    g: int = 190,
    b: int = 110,
    power: bool = True,
    bright: int = 100,
    cct: int = 30,
) -> StripState:
    return StripState(r=r, g=g, b=b, power=power, bright=bright, cct=cct)


def collect(scenario: UserScenario, states: list[StripState]) -> list:
    return list(scenario_frames(scenario, states))


def ticks(duration_sec: float) -> int:
    return max(1, int(round(duration_sec * STEPS_PER_SEC)))


def trans_ticks(transition_sec: float, total: int) -> int:
    return max(0, min(total, int(round(transition_sec * STEPS_PER_SEC))))


def bright_lerp(start: int, target: int, i: int, steps: int) -> int:
    return int(round(start + (target - start) * i / steps))


def fade_bright(start: int, i: int, steps: int) -> int:
    return int(round(start * (1 - i / steps)))


# ---------- 1. total_duration ----------


def test_total_duration_empty_scenario_is_zero():
    assert total_duration(make_scenario()) == 0.0
    assert total_duration(make_scenario(repeat_count=5)) == 0.0


def test_total_duration_sums_step_durations():
    scenario = make_scenario(
        make_step("color", duration_sec=2.0),
        make_step("pause", duration_sec=1.5),
        make_step("blink", duration_sec=0.5, count=3, period_sec=0.5),
        make_step("brightness", duration_sec=0.4, bright=10),
    )
    assert total_duration(scenario) == pytest.approx(4.4)


def test_total_duration_multiplied_by_repeat_count():
    scenario = make_scenario(
        make_step("color", duration_sec=1.0),
        make_step("pause", duration_sec=0.5),
        repeat_count=3,
    )
    assert total_duration(scenario) == pytest.approx(4.5)


def test_total_duration_rounded_to_tenth():
    scenario = make_scenario(
        *[make_step("pause", duration_sec=0.1) for _ in range(3)]
    )
    assert total_duration(scenario) == pytest.approx(0.3)

    repeated = make_scenario(
        *[make_step("pause", duration_sec=0.1) for _ in range(3)],
        repeat_count=2,
    )
    assert total_duration(repeated) == pytest.approx(0.6)


def test_total_duration_repeat_forever_is_none():
    with_steps = make_scenario(
        make_step("color", duration_sec=2.0),
        make_step("pause", duration_sec=1.0),
        repeat_forever=True,
    )
    assert total_duration(with_steps) is None
    assert total_duration(make_scenario(repeat_forever=True)) is None


# ---------- 2. Ленивость бесконечного повтора ----------


def test_infinite_scenario_is_lazy():
    scenario = make_scenario(
        make_step("color", rgb=(10, 20, 30), duration_sec=1.0, transition_sec=0.0),
        make_step("pause", duration_sec=0.5),
        repeat_forever=True,
    )
    gen = scenario_frames(scenario, [make_state()])
    assert hasattr(gen, "__next__")
    assert total_duration(scenario) is None

    frames = list(itertools.islice(gen, 25))
    assert len(frames) == 25
    assert all(frame.step_count == 2 for frame in frames)


def test_repeat_forever_cycles_steps():
    scenario = make_scenario(
        make_step("color", rgb=(10, 20, 30), duration_sec=1.0, transition_sec=0.0),
        make_step("pause", duration_sec=0.5),
        repeat_forever=True,
    )
    frames = list(itertools.islice(scenario_frames(scenario, [make_state()]), 30))
    assert [frame.step_index for frame in frames] == [0] * 10 + [1] * 5 + [0] * 10 + [1] * 5
    # Второй проход повторяет те же кадры (состояние уже целевое, переход 0).
    assert frames[:15] == frames[15:30]


# ---------- 3. Пустые шаги / пустые цели ----------


def test_empty_steps_yield_no_frames():
    assert collect(make_scenario(), [make_state()]) == []
    assert collect(make_scenario(repeat_forever=True), [make_state()]) == []
    assert collect(make_scenario(repeat_count=5), [make_state()]) == []


def test_empty_initial_states_yield_no_frames():
    scenario = make_scenario(make_step("color", duration_sec=1.0))
    assert collect(scenario, []) == []
    assert list(scenario_frames(scenario, ())) == []


# ---------- 4. Число кадров и поля ScenarioFrame ----------


@pytest.mark.parametrize(
    ("duration_sec", "expected_ticks"),
    [
        (5.0, 50),
        (2.0, 20),
        (1.0, 10),
        (0.1, 1),
        (0.04, 1),
        (0.0, 1),
    ],
)
def test_frames_per_step_follow_duration(duration_sec, expected_ticks):
    scenario = make_scenario(
        make_step("color", rgb=(1, 2, 3), duration_sec=duration_sec, transition_sec=0.0)
    )
    frames = collect(scenario, [make_state()])
    assert len(frames) == expected_ticks == max(
        1, int(round(duration_sec * STEPS_PER_SEC))
    )
    assert all(frame.step_index == 0 for frame in frames)
    assert all(frame.step_count == 1 for frame in frames)


def test_all_step_kinds_use_duration_ticks():
    kinds = ["color", "brightness", "power", "pause", "mystery"]
    long_steps = [make_step(kind, duration_sec=5.0) for kind in kinds]
    frames = collect(make_scenario(*long_steps), [make_state()])
    assert len(frames) == len(kinds) * 50
    for index in range(len(kinds)):
        block = frames[index * 50 : (index + 1) * 50]
        assert len(block) == 50
        assert all(frame.step_index == index for frame in block)
        assert all(frame.step_count == len(kinds) for frame in block)

    short_steps = [make_step(kind, duration_sec=0.1) for kind in kinds]
    short_frames = collect(make_scenario(*short_steps), [make_state()])
    assert len(short_frames) == len(kinds)
    assert [frame.step_index for frame in short_frames] == list(range(len(kinds)))


def test_scenario_frame_fields():
    scenario = make_scenario(
        make_step("color", duration_sec=1.0, transition_sec=0.0),
        make_step("pause", duration_sec=1.0),
    )
    frames = collect(scenario, [make_state()])
    assert len(frames) == 20
    assert [frame.step_index for frame in frames] == [0] * 10 + [1] * 10
    assert all(frame.step_count == 2 for frame in frames)
    assert all(isinstance(frame.frames, tuple) for frame in frames)
    assert all(len(frame.frames) == 1 for frame in frames)
    assert isinstance(frames[0].frames[0], Frame)


@pytest.mark.parametrize("target_count", [1, 2, 3, 8])
def test_frames_count_equals_targets_count(target_count):
    states = [make_state(bright=10 * (index + 1)) for index in range(target_count)]
    scenario = make_scenario(
        make_step("color", rgb=(10, 20, 30), duration_sec=1.0, transition_sec=0.5)
    )
    frames = collect(scenario, states)
    assert len(frames) == 10
    assert all(len(frame.frames) == target_count for frame in frames)
    assert all(isinstance(frame.frames, tuple) for frame in frames)


# ---------- 5. Шаг color ----------


def test_color_step_transition_interpolation():
    start_rgb: RGB = (0, 0, 0)
    target_rgb: RGB = (200, 100, 50)
    start_bright, target_bright = 10, 90
    scenario = make_scenario(
        make_step(
            "color",
            rgb=target_rgb,
            bright=target_bright,
            duration_sec=5.0,
            transition_sec=2.0,
        )
    )
    frames = collect(scenario, [make_state(r=0, g=0, b=0, bright=start_bright, power=True)])
    assert len(frames) == 50

    total = ticks(5.0)
    trans = trans_ticks(2.0, total)
    assert (total, trans) == (50, 20)

    for i in range(1, trans + 1):
        frame = frames[i - 1].frames[0]
        assert frame.rgb == lerp_rgb(start_rgb, target_rgb, i, trans)
        assert frame.bright == bright_lerp(start_bright, target_bright, i, trans)
        assert frame.power is None

    # Первый кадр отличается от старта, канал растёт монотонно.
    assert frames[0].frames[0].rgb != start_rgb
    reds = [frames[i].frames[0].rgb[0] for i in range(trans)]
    assert reds == sorted(reds)
    assert reds[0] < target_rgb[0]
    brights = [frames[i].frames[0].bright for i in range(trans)]
    assert brights == sorted(brights)
    assert brights[0] > start_bright

    # Конец перехода — ровно целевые значения.
    assert frames[trans - 1].frames[0].rgb == lerp_rgb(start_rgb, target_rgb, trans, trans)
    assert frames[trans - 1].frames[0].rgb == target_rgb
    assert frames[trans - 1].frames[0].bright == target_bright

    # Оставшиеся 30 кадров ничего не трогают.
    assert len(frames) - trans == 30
    assert all(frame.frames[0] == Frame() for frame in frames[trans:])


def test_color_step_auto_power_on_from_off_state():
    target_bright = 90
    scenario = make_scenario(
        make_step(
            "color",
            rgb=(200, 100, 50),
            bright=target_bright,
            duration_sec=5.0,
            transition_sec=2.0,
        )
    )
    frames = collect(
        scenario, [make_state(r=0, g=0, b=0, bright=100, power=False)]
    )
    first = frames[0].frames[0]
    assert first.power is True
    # Разгон яркости идёт от 0, а не от сохранённых 100.
    assert first.bright == bright_lerp(0, target_bright, 1, 20)
    assert first.bright != bright_lerp(100, target_bright, 1, 20)
    # Автовключение только в первом кадре перехода.
    assert all(frame.frames[0].power is None for frame in frames[1:20])


def test_color_step_power_none_when_already_on():
    scenario = make_scenario(
        make_step("color", rgb=(1, 2, 3), bright=50, duration_sec=5.0, transition_sec=2.0)
    )
    frames = collect(scenario, [make_state(power=True)])
    assert all(frame.frames[0].power is None for frame in frames)


def test_color_step_instant_transition():
    scenario = make_scenario(
        make_step("color", rgb=(1, 2, 3), bright=70, duration_sec=1.0, transition_sec=0.0)
    )
    frames = collect(scenario, [make_state(bright=10, power=True)])
    assert len(frames) == 10
    assert frames[0].frames[0] == Frame(rgb=(1, 2, 3), bright=70, power=None)
    assert all(frame.frames[0] == Frame() for frame in frames[1:])

    off_frames = collect(scenario, [make_state(bright=100, power=False)])
    assert off_frames[0].frames[0] == Frame(rgb=(1, 2, 3), bright=70, power=True)
    assert all(frame.frames[0] == Frame() for frame in off_frames[1:])


def test_color_step_updates_state_for_next_step():
    scenario = make_scenario(
        make_step("color", rgb=(255, 0, 0), bright=80, duration_sec=1.0, transition_sec=0.0),
        make_step("color", rgb=(0, 0, 255), bright=20, duration_sec=2.0, transition_sec=2.0),
    )
    frames = collect(scenario, [make_state(r=0, g=255, b=0, bright=50, power=True)])
    assert len(frames) == 30

    second_start = frames[10].frames[0]
    assert frames[10].step_index == 1
    # Интерполяция начинается от красного (результат первого шага), а не от зелёного.
    assert second_start.rgb == lerp_rgb((255, 0, 0), (0, 0, 255), 1, 20)
    assert second_start.rgb != lerp_rgb((0, 255, 0), (0, 0, 255), 1, 20)
    assert second_start.bright == bright_lerp(80, 20, 1, 20)
    assert second_start.bright != bright_lerp(50, 20, 1, 20)

    assert frames[29].frames[0].rgb == (0, 0, 255)
    assert frames[29].frames[0].bright == 20


def test_color_step_transition_clamped_by_duration():
    scenario = make_scenario(
        make_step("color", rgb=(9, 8, 7), bright=50, duration_sec=1.0, transition_sec=99.0)
    )
    frames = collect(scenario, [make_state(bright=10, power=True)])
    assert len(frames) == 10
    # Переход не длиннее шага: все кадры — переход, пустых нет.
    assert all(frame.frames[0].rgb is not None for frame in frames)
    assert frames[-1].frames[0].rgb == (9, 8, 7)
    assert frames[-1].frames[0].bright == 50


# ---------- 6. Шаг brightness ----------


def test_brightness_step_frames():
    start_bright, target_bright = 10, 90
    scenario = make_scenario(
        make_step(
            "brightness", bright=target_bright, duration_sec=5.0, transition_sec=2.0
        )
    )
    frames = collect(
        scenario, [make_state(r=10, g=20, b=30, bright=start_bright, power=True)]
    )
    assert len(frames) == 50
    assert all(frame.frames[0].rgb is None for frame in frames)
    assert all(frame.frames[0].power is None for frame in frames)

    for i in range(1, 21):
        assert frames[i - 1].frames[0].bright == bright_lerp(
            start_bright, target_bright, i, 20
        )
    brights = [frame.frames[0].bright for frame in frames[:20]]
    assert brights == sorted(brights)
    assert frames[19].frames[0].bright == target_bright
    assert all(frame.frames[0] == Frame() for frame in frames[20:])


def test_brightness_step_auto_power_on():
    scenario = make_scenario(
        make_step("brightness", bright=90, duration_sec=5.0, transition_sec=2.0)
    )
    frames = collect(scenario, [make_state(bright=100, power=False)])
    first = frames[0].frames[0]
    assert first.power is True
    assert first.bright == bright_lerp(0, 90, 1, 20)
    assert first.rgb is None
    assert all(frame.frames[0].power is None for frame in frames[1:20])


def test_brightness_step_instant():
    scenario = make_scenario(
        make_step("brightness", bright=35, duration_sec=1.0, transition_sec=0.0)
    )
    frames = collect(scenario, [make_state(bright=100, power=True)])
    assert len(frames) == 10
    assert frames[0].frames[0] == Frame(bright=35, power=None)
    assert all(frame.frames[0] == Frame() for frame in frames[1:])


def test_brightness_step_keeps_color():
    scenario = make_scenario(
        make_step("brightness", bright=40, duration_sec=1.0, transition_sec=0.0),
        make_step("color", rgb=(10, 20, 30), bright=40, duration_sec=1.0, transition_sec=1.0),
    )
    frames = collect(scenario, [make_state(r=10, g=20, b=30, bright=100, power=True)])
    # Цвет не сбросился на дефолтный: интерполяция того же цвета даёт его же.
    assert frames[10].frames[0].rgb == lerp_rgb((10, 20, 30), (10, 20, 30), 1, 10)
    assert frames[10].frames[0].rgb == (10, 20, 30)
    assert frames[10].frames[0].rgb != lerp_rgb((255, 190, 110), (10, 20, 30), 1, 10)


# ---------- 7. Шаг power ----------


def test_power_off_with_fade():
    scenario = make_scenario(
        make_step("power", power=False, duration_sec=5.0, transition_sec=2.0)
    )
    frames = collect(scenario, [make_state(r=5, g=6, b=7, bright=100, power=True)])
    assert len(frames) == 50
    assert all(frame.frames[0].rgb is None for frame in frames)

    for i in range(1, 21):
        frame = frames[i - 1].frames[0]
        assert frame.bright == fade_bright(100, i, 20)
        assert frame.power is (False if i == 20 else None)

    brights = [frame.frames[0].bright for frame in frames[:20]]
    assert brights == sorted(brights, reverse=True)
    assert brights[0] < 100
    last = frames[19].frames[0]
    assert last.power is False
    assert last.bright == 0
    assert all(frame.frames[0] == Frame() for frame in frames[20:])


def test_power_off_without_transition():
    scenario = make_scenario(
        make_step("power", power=False, duration_sec=1.0, transition_sec=0.0)
    )
    frames = collect(scenario, [make_state(bright=100, power=True)])
    assert len(frames) == 10
    assert frames[0].frames[0] == Frame(power=False)
    assert all(frame.frames[0] == Frame() for frame in frames[1:])


def test_power_on_from_off():
    scenario = make_scenario(
        make_step("power", power=True, duration_sec=1.0, transition_sec=2.0)
    )
    frames = collect(scenario, [make_state(bright=0, power=False)])
    assert len(frames) == 10
    assert frames[0].frames[0] == Frame(power=True)
    assert all(frame.frames[0] == Frame() for frame in frames[1:])


def test_power_on_already_on_is_noop():
    scenario = make_scenario(
        make_step("power", power=True, duration_sec=1.0, transition_sec=2.0)
    )
    frames = collect(scenario, [make_state(bright=42, power=True)])
    assert len(frames) == 10
    assert all(frame.frames[0] == Frame() for frame in frames)


def test_power_off_already_off_is_noop():
    scenario = make_scenario(
        make_step("power", power=False, duration_sec=1.0, transition_sec=2.0)
    )
    frames = collect(scenario, [make_state(bright=0, power=False)])
    assert len(frames) == 10
    assert all(frame.frames[0] == Frame() for frame in frames)


# ---------- 8. Шаг pause ----------


def test_pause_frames_empty_and_state_kept():
    scenario = make_scenario(
        make_step("pause", duration_sec=2.0, transition_sec=1.0),
        make_step("power", power=False, duration_sec=2.0, transition_sec=2.0),
    )
    frames = collect(scenario, [make_state(bright=60, power=True)])
    assert len(frames) == 40
    pause_block = frames[:20]
    assert all(frame.step_index == 0 for frame in pause_block)
    assert all(frame.frames[0] == Frame() for frame in pause_block)

    # Состояние после pause не изменилось: затухание стартует от 60.
    fade = frames[20:]
    assert fade[0].step_index == 1
    assert fade[0].frames[0].bright == fade_bright(60, 1, 20)
    assert fade[0].frames[0].bright != fade_bright(100, 1, 20)


def test_pause_short_duration_one_frame():
    scenario = make_scenario(make_step("pause", duration_sec=0.1))
    frames = collect(scenario, [make_state()])
    assert len(frames) == 1
    assert frames[0].frames[0] == Frame()


# ---------- 9. Шаг blink ----------


@pytest.mark.parametrize(
    ("count", "period_sec", "expected_ticks"),
    [
        (1, 0.1, 1),
        (3, 0.5, 15),
        (2, 1.0, 20),
        (20, 0.5, 100),
        (2, 10.0, 200),
        (0, 0.5, 5),  # count -> 1
        (25, 0.5, 100),  # count -> 20
    ],
)
def test_blink_total_frames(count, period_sec, expected_ticks):
    scenario = make_scenario(
        make_step("blink", count=count, period_sec=period_sec, duration_sec=99.0)
    )
    frames = collect(scenario, [make_state()])
    per_period = max(1, int(round(period_sec * STEPS_PER_SEC)))
    clamped_count = max(1, min(20, count))
    assert len(frames) == expected_ticks == clamped_count * per_period
    assert all(frame.step_index == 0 for frame in frames)


def test_blink_frame_pattern():
    scenario = make_scenario(
        make_step(
            "blink",
            rgb=(0, 255, 0),
            bright=70,
            count=2,
            period_sec=0.5,
            duration_sec=2.0,
        )
    )
    frames = collect(scenario, [make_state(r=1, g=2, b=3, bright=100, power=True)])
    assert [frame.frames[0] for frame in frames] == [
        Frame(rgb=(0, 255, 0), bright=70, power=True),  # вспышка 1, on
        Frame(),
        Frame(power=False),  # первый off-тик
        Frame(),
        Frame(),
        Frame(power=True),  # вспышка 2, on (без rgb/bright)
        Frame(),
        Frame(power=False),
        Frame(),
        Frame(),
    ]


def test_blink_first_frame_has_color():
    scenario = make_scenario(
        make_step(
            "blink", rgb=(10, 20, 30), bright=55, count=3, period_sec=1.0, duration_sec=1.0
        )
    )
    frames = collect(scenario, [make_state(power=True)])
    first = frames[0].frames[0]
    assert first.rgb == (10, 20, 30)
    assert first.bright == 55
    assert first.power is True
    # rgb/bright задаются только первым кадром.
    assert all(frame.frames[0].rgb is None for frame in frames[1:])
    assert all(frame.frames[0].bright is None for frame in frames[1:])


def test_blink_subsequent_flashes_start_on():
    scenario = make_scenario(
        make_step(
            "blink", rgb=(10, 20, 30), bright=55, count=3, period_sec=0.5, duration_sec=1.0
        )
    )
    frames = collect(scenario, [make_state()])
    per_period = 5
    for flash in range(1, 3):
        start = frames[flash * per_period].frames[0]
        assert start == Frame(power=True)


def test_blink_state_power_off_when_off_ticks():
    scenario = make_scenario(
        make_step("blink", rgb=(10, 20, 30), bright=55, count=2, period_sec=0.5),
        make_step("power", power=True, duration_sec=0.1),
    )
    frames = collect(scenario, [make_state(power=True)])
    # После blink с off-тиками цель выключена, поэтому power-on даёт кадр включения.
    assert frames[10].step_index == 1
    assert frames[10].frames[0] == Frame(power=True)


def test_blink_no_off_ticks_keeps_power_on():
    scenario = make_scenario(
        make_step("blink", rgb=(10, 20, 30), bright=55, count=3, period_sec=0.1),
        make_step("power", power=True, duration_sec=0.1),
    )
    frames = collect(scenario, [make_state(power=True)])
    blink_frames = frames[:3]
    # period 0.1 -> один тик периода, off_ticks == 0: всегда on.
    assert all(frame.frames[0].power is True for frame in blink_frames)
    assert [frame.frames[0] for frame in blink_frames] == [
        Frame(rgb=(10, 20, 30), bright=55, power=True),
        Frame(power=True),
        Frame(power=True),
    ]
    # Цель осталась включённой: power-on ничего не делает.
    assert frames[3].step_index == 1
    assert frames[3].frames[0] == Frame()


# ---------- 10. Неизвестный kind ----------


def test_unknown_kind_behaves_like_pause():
    unknown = make_scenario(
        make_step("mystery", duration_sec=2.0, transition_sec=1.0),
        make_step("power", power=False, duration_sec=1.0, transition_sec=1.0),
    )
    pause = make_scenario(
        make_step("pause", duration_sec=2.0, transition_sec=1.0),
        make_step("power", power=False, duration_sec=1.0, transition_sec=1.0),
    )
    initial = [make_state(bright=60, power=True)]
    unknown_frames = collect(unknown, initial)
    pause_frames = collect(pause, initial)

    assert len(unknown_frames) == 30
    assert all(frame.frames[0] == Frame() for frame in unknown_frames[:20])
    assert unknown_frames == pause_frames
    # Состояние не изменилось: затухание стартует от 60.
    assert unknown_frames[20].frames[0].bright == fade_bright(60, 1, 10)


# ---------- 11. Повторы ----------


def test_repeat_count_doubles_frames():
    steps = [
        make_step("color", rgb=(1, 2, 3), duration_sec=1.0, transition_sec=0.0),
        make_step("pause", duration_sec=0.5),
    ]
    single = collect(make_scenario(*steps), [make_state()])
    doubled = collect(make_scenario(*steps, repeat_count=2), [make_state()])
    assert len(single) == 15
    assert len(doubled) == 30
    assert doubled[:15] == single
    assert [frame.step_index for frame in doubled] == [0] * 10 + [1] * 5 + [0] * 10 + [1] * 5


def test_state_carries_between_passes():
    scenario = make_scenario(
        make_step(
            "color", rgb=(255, 0, 0), bright=90, duration_sec=1.0, transition_sec=1.0
        ),
        repeat_count=2,
    )
    frames = collect(
        scenario, [make_state(r=0, g=0, b=0, bright=10, power=True)]
    )
    assert len(frames) == 20
    # Первый проход идёт от исходного состояния.
    assert frames[0].frames[0].rgb == lerp_rgb((0, 0, 0), (255, 0, 0), 1, 10)
    assert frames[0].frames[0].rgb != (255, 0, 0)
    assert frames[9].frames[0].rgb == (255, 0, 0)
    # Второй проход стартует от конечного цвета/яркости первого.
    assert frames[10].step_index == 0
    assert frames[10].frames[0].rgb == (255, 0, 0)
    assert frames[10].frames[0].bright == 90
    assert frames[10].frames[0].bright != 10


def test_repeat_forever_keeps_state_between_passes():
    scenario = make_scenario(
        make_step("color", rgb=(255, 0, 0), bright=90, duration_sec=1.0, transition_sec=1.0),
        repeat_forever=True,
    )
    frames = list(
        itertools.islice(
            scenario_frames(scenario, [make_state(r=0, g=0, b=0, bright=10, power=True)]), 25
        )
    )
    assert len(frames) == 25
    assert frames[10].frames[0].rgb == (255, 0, 0)
    assert frames[20].frames[0].rgb == (255, 0, 0)
    assert frames[10].frames[0].bright == 90


# ---------- 12. Независимость целей ----------


def test_two_targets_get_own_frames():
    target_rgb: RGB = (100, 50, 0)
    scenario = make_scenario(
        make_step(
            "color", rgb=target_rgb, bright=60, duration_sec=3.0, transition_sec=2.0
        )
    )
    first = make_state(r=0, g=0, b=0, bright=100, power=True)
    second = make_state(r=200, g=200, b=200, bright=20, power=True)
    frames = collect(scenario, [first, second])
    assert len(frames) == 30
    assert all(len(frame.frames) == 2 for frame in frames)

    for i in range(1, 21):
        frame_a, frame_b = frames[i - 1].frames
        assert frame_a == Frame(
            rgb=lerp_rgb((0, 0, 0), target_rgb, i, 20),
            bright=bright_lerp(100, 60, i, 20),
            power=None,
        )
        assert frame_b == Frame(
            rgb=lerp_rgb((200, 200, 200), target_rgb, i, 20),
            bright=bright_lerp(20, 60, i, 20),
            power=None,
        )
        if i < 20:  # до конца перехода цели идут от своих стартов
            assert frame_a.rgb != frame_b.rgb
            assert frame_a.bright != frame_b.bright

    # На конце перехода обе цели пришли к целевым значениям.
    assert frames[19].frames[0].rgb == frames[19].frames[1].rgb == target_rgb
    assert frames[19].frames[0].bright == frames[19].frames[1].bright == 60
    assert all(frame.frames[0] == Frame() for frame in frames[20:])
    assert all(frame.frames[1] == Frame() for frame in frames[20:])


def test_two_targets_keep_own_state():
    scenario = make_scenario(
        make_step("power", power=False, duration_sec=0.1, transition_sec=0.0),
        make_step("power", power=True, duration_sec=0.1),
        make_step("power", power=False, duration_sec=2.0, transition_sec=2.0),
    )
    bright_a, bright_b = 100, 20
    frames = collect(
        scenario,
        [
            make_state(bright=bright_a, power=True),
            make_state(bright=bright_b, power=True),
        ],
    )
    assert len(frames) == 22
    assert [frame.step_index for frame in frames] == [0, 1] + [2] * 20

    # Выключение без перехода сохраняет яркость каждой цели отдельно,
    # включение её не меняет — поэтому затухание стартует от разных значений.
    fade = frames[2:]
    for i in range(1, 21):
        frame_a, frame_b = fade[i - 1].frames
        assert frame_a.bright == fade_bright(bright_a, i, 20)
        assert frame_b.bright == fade_bright(bright_b, i, 20)
    assert fade[0].frames[0].bright != fade[0].frames[1].bright
    assert fade[0].frames[0].bright == fade_bright(bright_a, 1, 20)
    assert fade[0].frames[1].bright == fade_bright(bright_b, 1, 20)
    assert fade[-1].frames[0] == Frame(bright=0, power=False)
    assert fade[-1].frames[1] == Frame(bright=0, power=False)


def test_three_targets_frames_independent():
    scenario = make_scenario(
        make_step("brightness", bright=50, duration_sec=2.0, transition_sec=2.0)
    )
    states = [
        make_state(bright=0, power=True),
        make_state(bright=50, power=True),
        make_state(bright=100, power=True),
    ]
    frames = collect(scenario, states)
    assert len(frames) == 20
    assert all(len(frame.frames) == 3 for frame in frames)

    first_tick = frames[0].frames
    assert [frame.bright for frame in first_tick] == [
        bright_lerp(0, 50, 1, 20),
        bright_lerp(50, 50, 1, 20),
        bright_lerp(100, 50, 1, 20),
    ]
    assert len({frame.bright for frame in first_tick}) == 3
    assert all(frame.rgb is None for frame in first_tick)

    last_tick = frames[-1].frames
    assert [frame.bright for frame in last_tick] == [50, 50, 50]
