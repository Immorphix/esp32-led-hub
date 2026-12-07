"""Состояние ленты и математика плавных переходов.

Чистый слой: ни Tk, ни serial, ни таймеров. Кто и когда вызывает шаги —
решает UI/приложение.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterator

RGB = tuple[int, int, int]


@dataclass(frozen=True)
class StripState:
    """Снимок одной ленты, как он лежит в конфиге."""

    r: int = 255
    g: int = 190
    b: int = 110
    power: bool = True
    bright: int = 100
    cct: int = 30

    @property
    def rgb(self) -> RGB:
        return (self.r, self.g, self.b)

    def scaled(self, brightness: int | None = None) -> RGB:
        """Цвет с учётом яркости в процентах."""
        factor = (self.bright if brightness is None else brightness) / 100.0
        return (int(self.r * factor), int(self.g * factor), int(self.b * factor))

    def with_rgb(self, rgb: RGB) -> StripState:
        return replace(self, r=rgb[0], g=rgb[1], b=rgb[2])

    def with_power(self, power: bool) -> StripState:
        return replace(self, power=power)

    def with_bright(self, bright: int) -> StripState:
        return replace(self, bright=max(0, min(100, int(bright))))

    def to_dict(self) -> dict:
        return {
            "r": self.r,
            "g": self.g,
            "b": self.b,
            "power": self.power,
            "bright": self.bright,
            "cct": self.cct,
        }

    @classmethod
    def from_dict(cls, data: dict) -> StripState:
        return cls(
            r=int(data.get("r", 255)),
            g=int(data.get("g", 190)),
            b=int(data.get("b", 110)),
            power=bool(data.get("power", True)),
            bright=int(data.get("bright", 100)),
            cct=int(data.get("cct", 30)),
        )


def lerp_rgb(start: RGB, end: RGB, step: int, steps: int) -> RGB:
    """Цвет на шаге `step` из `steps` (0 — start, steps — end)."""
    if steps <= 0:
        return end
    ratio = max(0, min(1, step / steps))
    return tuple(  # type: ignore[return-value]
        int(round(a + (b - a) * ratio)) for a, b in zip(start, end)
    )


def fade_steps(start: RGB, end: RGB, steps: int) -> Iterator[RGB]:
    """Последовательность цветов перехода, включая конечный."""
    for step in range(1, steps + 1):
        yield lerp_rgb(start, end, step, steps)


def cycle_pair(colors: list[RGB], fallback_first: RGB, fallback_second: RGB) -> tuple[RGB, RGB]:
    """Два разных цвета для переливания: первый из списка, второй — следующий."""
    if not colors:
        return fallback_first, fallback_second
    first = colors[0]
    for color in colors[1:]:
        if color != first:
            return first, color
    return first, fallback_second
