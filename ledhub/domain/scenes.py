"""Сценарии: ночное окно и цели применения команд.

Чистый слой без Tk и таймеров: только вычисления по времени и настройкам.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time

TARGET_BOTH = 0


def parse_hhmm(value: str) -> time | None:
    """«23:00» -> time(23, 0). Мусор -> None (как старый try/except)."""
    try:
        hour, minute = value.split(":")
        return time(int(hour), int(minute))
    except (AttributeError, TypeError, ValueError):
        return None


def is_night_time(now: time, start: str, end: str) -> bool:
    """Окно ночного режима; корректно переходит через полночь."""
    start_time = parse_hhmm(start)
    end_time = parse_hhmm(end)
    if start_time is None or end_time is None:
        return False
    if start_time <= end_time:
        return start_time <= now <= end_time
    return start_time <= now or now <= end_time


def night_target_prefixes(target: int) -> list[str]:
    """Цель сценария -> префиксы команд. 0 = обе ленты, 1/2 = конкретная."""
    if target == TARGET_BOTH:
        return ["1", "2"]
    if target == 2:
        return ["2"]
    return ["1"]


def ui_matches_target(scene_target: int, ui_target: int) -> bool:
    """Показывать ли в UI состояние сценария при текущем выборе ленты."""
    if scene_target == TARGET_BOTH:
        return True
    return ui_target in (TARGET_BOTH, scene_target)


@dataclass(frozen=True)
class NightAction:
    """Что сделать при входе в ночной режим."""

    prefixes: tuple[str, ...]
    rgb: tuple[int, int, int]
    bright: int
    slots: tuple[int, ...] = ()


def plan_night_action(target: int, color: tuple[int, int, int], bright: int) -> NightAction:
    """Команды ночного режима: включить и залить цветом с яркостью."""
    return NightAction(
        prefixes=tuple(night_target_prefixes(int(target))),
        rgb=tuple(color),  # type: ignore[arg-type]
        bright=max(0, min(100, int(bright))),
    )


def plan_night_slots(indices: tuple[int, ...] | list[int], color: tuple[int, int, int], bright: int) -> NightAction:
    """Ночное действие для реальных слотов (1-based индексы app.slots)."""
    return NightAction(
        prefixes=(),
        rgb=tuple(color),  # type: ignore[arg-type]
        bright=max(0, min(100, int(bright))),
        slots=tuple(int(index) for index in indices),
    )
