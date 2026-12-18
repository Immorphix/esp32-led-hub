"""Кадры анимаций fade/cycle/motion.

Чистый слой: ни Qt, ни таймеров, ни serial. UI/контроллер решает, когда
вызывать next(frame) и как отправлять команды.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Iterator

from .strips import RGB, lerp_rgb

STEPS_PER_SEC = 10
WHITE: RGB = (255, 255, 255)


@dataclass(frozen=True)
class Frame:
    """Изменение одной ленты; None означает «поле не трогать»."""

    rgb: RGB | None = None
    bright: int | None = None
    power: bool | None = None


@dataclass(frozen=True)
class MotionFrame:
    strip1: Frame = field(default_factory=Frame)
    strip2: Frame = field(default_factory=Frame)
    frames: tuple[Frame, ...] = ()


def fade_out_frames(
    duration_sec: float, steps_per_sec: int = STEPS_PER_SEC
) -> Iterator[Frame]:
    """Плавно гасит яркость до 0; последний кадр выключает ленту."""
    steps = max(1, int(round(duration_sec * steps_per_sec)))
    for step in range(1, steps + 1):
        factor = 1.0 - step / steps
        yield Frame(
            bright=int(round(factor * 100)),
            power=step < steps,
        )


def cycle_frames(
    color1: RGB,
    color2: RGB,
    duration_sec: float,
    steps_per_sec: int = STEPS_PER_SEC,
) -> Iterator[Frame]:
    """Бесконечное переливание двух цветов по синусу (как в legacy)."""
    steps = max(1, int(round(duration_sec * steps_per_sec)))
    step = 0
    while True:
        progress = (step % steps) / steps
        factor = (math.sin(progress * math.tau) + 1.0) / 2.0
        yield Frame(rgb=lerp_rgb(color1, color2, int(round(factor * 1000)), 1000))
        step += 1


def motion_frames(
    total_time: int,
    s1_fade: int,
    s1_color: RGB,
    s2_fade: int,
    s2_color: RGB,
    steps_per_sec: int = STEPS_PER_SEC,
) -> Iterator[MotionFrame]:
    """PIR-сценарий: белый -> цвет, затем яркость -> 0 и off."""
    total_steps = max(1, int(round(total_time * steps_per_sec)))
    phase1 = max(0, min(total_steps, int(round(s1_fade * steps_per_sec))))
    phase2 = max(0, min(total_steps, int(round(s2_fade * steps_per_sec))))
    for step in range(total_steps + 1):
        yield MotionFrame(
            strip1=_motion_strip(step, total_steps, phase1, s1_color),
            strip2=_motion_strip(step, total_steps, phase2, s2_color),
        )


def motion_frames_for(
    total_time: int,
    profiles: Sequence[tuple[int, RGB]],
    steps_per_sec: int = STEPS_PER_SEC,
) -> Iterator[MotionFrame]:
    """PIR для произвольного числа лент; profiles = [(fade_sec, color), ...]."""
    if not profiles:
        return
    total_steps = max(1, int(round(total_time * steps_per_sec)))
    phase_steps = [
        max(0, min(total_steps, int(round(fade * steps_per_sec))))
        for fade, _color in profiles
    ]
    colors = [color for _fade, color in profiles]
    for step in range(total_steps + 1):
        yield MotionFrame(
            frames=tuple(
                _motion_strip(step, total_steps, phase, color)
                for phase, color in zip(phase_steps, colors)
            )
        )


def _motion_strip(step: int, total_steps: int, phase_steps: int, color: RGB) -> Frame:
    if step >= total_steps:
        return Frame(rgb=color, power=False)
    if phase_steps <= 0:
        factor = 1.0 - step / total_steps
        return Frame(rgb=color, bright=int(round(factor * 100)), power=True)
    if step <= phase_steps:
        return Frame(
            rgb=lerp_rgb(WHITE, color, step, phase_steps),
            bright=100,
            power=True,
        )
    factor = 1.0 - (step - phase_steps) / max(1, total_steps - phase_steps)
    return Frame(rgb=color, bright=int(round(factor * 100)), power=True)