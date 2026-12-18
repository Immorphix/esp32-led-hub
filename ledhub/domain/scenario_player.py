"""Генерация кадров пользовательских сценариев (без Qt и serial)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterator, Sequence

from ..config import ScenarioStep, UserScenario
from .animations import Frame, STEPS_PER_SEC
from .strips import StripState, lerp_rgb

TICK_MS = 1000 // STEPS_PER_SEC


@dataclass(frozen=True)
class ScenarioFrame:
    """Один тик сценария: номер шага (0-based), всего шагов и кадры для каждой цели."""

    step_index: int
    step_count: int
    frames: tuple[Frame, ...]


def total_duration(scenario: UserScenario) -> float | None:
    """Полная длительность сценария в секундах или None для бесконечного повтора."""
    if scenario.repeat_forever:
        return None
    seconds = sum(float(step.duration_sec) for step in scenario.steps)
    return round(seconds * max(1, int(scenario.repeat_count)), 1)


def scenario_frames(
    scenario: UserScenario,
    initial_states: Sequence[StripState],
    steps_per_sec: int = STEPS_PER_SEC,
) -> Iterator[ScenarioFrame]:
    """Ленивый поток тиков сценария; состояния целей живут между проходами."""
    if not scenario.steps or not initial_states:
        return
    sps = max(1, int(steps_per_sec))
    step_count = len(scenario.steps)
    states = list(initial_states)
    passes = -1 if scenario.repeat_forever else max(1, int(scenario.repeat_count))
    done = 0
    while passes < 0 or done < passes:
        for step_index, step in enumerate(scenario.steps):
            per_target: list[list[Frame]] = []
            new_states: list[StripState] = []
            for state in states:
                frames, next_state = _step_frames(step, state, sps)
                per_target.append(frames)
                new_states.append(next_state)
            for tick in range(len(per_target[0])):
                yield ScenarioFrame(
                    step_index=step_index,
                    step_count=step_count,
                    frames=tuple(target[tick] for target in per_target),
                )
            states = new_states
        done += 1


def _clamp_bright(value: int) -> int:
    """Яркость в пределах 0..100."""
    return max(0, min(100, int(value)))


def _step_ticks(step: ScenarioStep, sps: int) -> int:
    """Число тиков шага по длительности (не меньше одного)."""
    return max(1, int(round(float(step.duration_sec) * sps)))


def _trans_ticks(step: ScenarioStep, sps: int, total_ticks: int) -> int:
    """Число тиков перехода, ограниченное длительностью шага."""
    return max(0, min(total_ticks, int(round(float(step.transition_sec) * sps))))


def _step_frames(
    step: ScenarioStep, state: StripState, sps: int
) -> tuple[list[Frame], StripState]:
    """Кадры одного шага для одной цели и состояние после шага."""
    if step.kind == "color":
        return _color_step(step, state, sps)
    if step.kind == "brightness":
        return _brightness_step(step, state, sps)
    if step.kind == "power":
        return _power_step(step, state, sps)
    if step.kind == "blink":
        return _blink_step(step, state, sps)
    # pause и неизвестные kind: шаг ничего не меняет.
    total_ticks = _step_ticks(step, sps)
    return [Frame() for _ in range(total_ticks)], state


def _color_step(
    step: ScenarioStep, state: StripState, sps: int
) -> tuple[list[Frame], StripState]:
    """Смена цвета; выключенная лента включается с плавным появлением."""
    target_bright = _clamp_bright(step.bright)
    was_on = state.power
    start_bright = state.bright if was_on else 0
    total_ticks = _step_ticks(step, sps)
    trans_ticks = _trans_ticks(step, sps, total_ticks)
    frames: list[Frame] = []
    if trans_ticks > 0:
        for i in range(1, trans_ticks + 1):
            frames.append(
                Frame(
                    rgb=lerp_rgb(state.rgb, step.rgb, i, trans_ticks),
                    bright=int(
                        round(start_bright + (target_bright - start_bright) * i / trans_ticks)
                    ),
                    power=True if (i == 1 and not was_on) else None,
                )
            )
        frames.extend([Frame()] * (total_ticks - trans_ticks))
    else:
        frames.append(
            Frame(rgb=step.rgb, bright=target_bright, power=True if not was_on else None)
        )
        frames.extend([Frame()] * (total_ticks - 1))
    new_state = replace(
        state,
        r=step.rgb[0],
        g=step.rgb[1],
        b=step.rgb[2],
        bright=target_bright,
        power=True,
    )
    return frames, new_state


def _brightness_step(
    step: ScenarioStep, state: StripState, sps: int
) -> tuple[list[Frame], StripState]:
    """Смена яркости; цвет цели не меняется."""
    target_bright = _clamp_bright(step.bright)
    was_on = state.power
    start_bright = state.bright if was_on else 0
    total_ticks = _step_ticks(step, sps)
    trans_ticks = _trans_ticks(step, sps, total_ticks)
    frames: list[Frame] = []
    if trans_ticks > 0:
        for i in range(1, trans_ticks + 1):
            frames.append(
                Frame(
                    bright=int(
                        round(start_bright + (target_bright - start_bright) * i / trans_ticks)
                    ),
                    power=True if (i == 1 and not was_on) else None,
                )
            )
        frames.extend([Frame()] * (total_ticks - trans_ticks))
    else:
        frames.append(Frame(bright=target_bright, power=True if not was_on else None))
        frames.extend([Frame()] * (total_ticks - 1))
    new_state = replace(state, bright=target_bright, power=True)
    return frames, new_state


def _power_step(
    step: ScenarioStep, state: StripState, sps: int
) -> tuple[list[Frame], StripState]:
    """Включение/выключение; выключение может быть плавным затуханием."""
    total_ticks = _step_ticks(step, sps)
    trans_ticks = _trans_ticks(step, sps, total_ticks)
    frames: list[Frame] = []
    if step.power:
        # Включение: переход игнорируется.
        if state.power:
            frames = [Frame()] * total_ticks
        else:
            frames = [Frame(power=True)] + [Frame()] * (total_ticks - 1)
        new_state = replace(state, power=True)
    elif not state.power:
        # Уже выключено: шаг ничего не делает.
        frames = [Frame()] * total_ticks
        new_state = state
    elif trans_ticks > 0:
        for i in range(1, trans_ticks + 1):
            frames.append(
                Frame(
                    bright=int(round(state.bright * (1 - i / trans_ticks))),
                    power=False if i == trans_ticks else None,
                )
            )
        frames.extend([Frame()] * (total_ticks - trans_ticks))
        new_state = replace(state, bright=0, power=False)
    else:
        frames = [Frame(power=False)] + [Frame()] * (total_ticks - 1)
        new_state = replace(state, power=False)
    return frames, new_state


def _blink_step(
    step: ScenarioStep, state: StripState, sps: int
) -> tuple[list[Frame], StripState]:
    """Вспышки count раз с периодом period_sec."""
    count = max(1, min(20, int(step.count)))
    target_bright = _clamp_bright(step.bright)
    ticks_per_period = max(1, int(round(float(step.period_sec) * sps)))
    total_ticks = count * ticks_per_period
    on_ticks = max(1, ticks_per_period // 2)
    off_ticks = ticks_per_period - on_ticks
    frames: list[Frame] = []
    for flash in range(count):
        base = flash * ticks_per_period
        for i in range(on_ticks):
            if flash == 0 and i == 0:
                frames.append(Frame(rgb=step.rgb, bright=target_bright, power=True))
            elif i == 0:
                frames.append(Frame(power=True))
            else:
                frames.append(Frame())
        if off_ticks > 0:
            for i in range(off_ticks):
                frames.append(Frame(power=False) if i == 0 else Frame())
    new_state = replace(
        state,
        r=step.rgb[0],
        g=step.rgb[1],
        b=step.rgb[2],
        bright=target_bright,
        power=off_ticks <= 0,
    )
    return frames, new_state
