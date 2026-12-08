"""Конфигурация приложения: разбор и запись led_hub_config.json.

Чистый слой без UI: frozen dataclasses описывают снимок настроек, mapping —
его JSON-представление. Битый файл, неверные поля и ошибки ввода-вывода молча
игнорируются, остаются значения по умолчанию.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG_FILE = "led_hub_config.json"

RGB = tuple[int, int, int]

DEFAULT_STRIP_STATES: list[dict[str, Any]] = [
    {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
    {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
]
DEFAULT_STRIP_NAMES: list[str] = ["Коридор", "Комната"]
DEFAULT_TARGET = 0
DEFAULT_PORT: str | None = None
DEFAULT_BAUD: int | None = None


@dataclass(frozen=True)
class MotionScene:
    """Сценарий движения: две ступени с затуханием и цветом."""

    enabled: bool = True
    total_time: int = 60
    target: int = 0
    s1_fade: int = 5
    s1_color: RGB = (255, 0, 0)
    s2_fade: int = 10
    s2_color: RGB = (0, 0, 255)


@dataclass(frozen=True)
class NightScene:
    """Ночной сценарий: окно времени, цвет и яркость."""

    enabled: bool = True
    start: str = "23:00"
    end: str = "07:00"
    target: int = 1
    color: RGB = (255, 40, 0)
    bright: int = 5


@dataclass(frozen=True)
class Scenarios:
    """Оба автоматических сценария."""

    motion: MotionScene = field(default_factory=MotionScene)
    night: NightScene = field(default_factory=NightScene)


def _as_int(value: Any, default: int) -> int:
    """int(value), а для мусора — default (старый IntVar падал в общий except)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_color(value: Any, default: RGB) -> RGB:
    """Цвет принимается только как список/кортеж ровно из трёх int."""
    if (
        isinstance(value, (list, tuple))
        and len(value) == 3
        and all(isinstance(channel, int) for channel in value)
    ):
        return (value[0], value[1], value[2])
    return default


def _as_str(value: Any, default: str) -> str:
    return value if isinstance(value, str) else default


def _clean_names(value: Any, default: list[str]) -> list[str]:
    """str() + схлопывание пробелов; нужны >=2 непустых уникальных без регистра."""
    if not isinstance(value, list) or len(value) < 2:
        return list(default)
    cleaned = [" ".join(str(name).split()) for name in value]
    if not all(cleaned):
        return list(default)
    if len({name.casefold() for name in cleaned}) != len(cleaned):
        return list(default)
    return cleaned


def _clean_ble_names(value: Any) -> dict[str, str]:
    """Имена BLE-лент по MAC: только валидные MAC и непустые имена."""
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, str] = {}
    for mac, name in value.items():
        if not isinstance(mac, str) or not isinstance(name, str):
            continue
        key = mac.strip().lower()
        if (
            len(key) != 17
            or any(key[i] != ":" for i in range(2, 17, 3))
            or not all(c in "0123456789abcdef" for i, c in enumerate(key) if i % 3 != 2)
        ):
            continue
        clean = " ".join(name.split())[:32]
        if clean:
            result[key] = clean
    return result


def _clean_mac(value: Any) -> str:
    """Один MAC в нижнем регистре или пустая строка."""
    if not isinstance(value, str):
        return ""
    key = value.strip().lower()
    if (
        len(key) != 17
        or any(key[i] != ":" for i in range(2, 17, 3))
        or not all(c in "0123456789abcdef" for i, c in enumerate(key) if i % 3 != 2)
    ):
        return ""
    return key


def _motion_from(raw: Any, default: MotionScene) -> MotionScene:
    if not isinstance(raw, Mapping):
        return default
    return MotionScene(
        enabled=bool(raw.get("enabled", default.enabled)),
        total_time=_as_int(raw.get("total_time"), default.total_time),
        target=_as_int(raw.get("target"), default.target),
        s1_fade=_as_int(raw.get("s1_fade"), default.s1_fade),
        s1_color=_as_color(raw.get("s1_color"), default.s1_color),
        s2_fade=_as_int(raw.get("s2_fade"), default.s2_fade),
        s2_color=_as_color(raw.get("s2_color"), default.s2_color),
    )


def _night_from(raw: Any, default: NightScene) -> NightScene:
    if not isinstance(raw, Mapping):
        return default
    return NightScene(
        enabled=bool(raw.get("enabled", default.enabled)),
        start=_as_str(raw.get("start"), default.start),
        end=_as_str(raw.get("end"), default.end),
        target=_as_int(raw.get("target"), default.target),
        color=_as_color(raw.get("color"), default.color),
        bright=_as_int(raw.get("bright"), default.bright),
    )


def _scenarios_from(raw: Any, default: Scenarios) -> Scenarios:
    if not isinstance(raw, Mapping):
        return default
    return Scenarios(
        motion=_motion_from(raw.get("motion"), default.motion),
        night=_night_from(raw.get("night"), default.night),
    )


@dataclass(frozen=True)
class AppConfig:
    """Полный снимок led_hub_config.json."""

    strip_states: list[dict[str, Any]] = field(
        default_factory=lambda: [dict(state) for state in DEFAULT_STRIP_STATES]
    )
    strip_names: list[str] = field(default_factory=lambda: list(DEFAULT_STRIP_NAMES))
    ble_names: dict[str, str] = field(default_factory=dict)
    target: int = DEFAULT_TARGET
    target_mac: str = ""
    port: str | None = DEFAULT_PORT
    baud: int | None = DEFAULT_BAUD
    scenarios: Scenarios = field(default_factory=Scenarios)

    def to_mapping(self) -> dict[str, Any]:
        """JSON-представление в порядке ключей старого save_config."""
        motion = self.scenarios.motion
        night = self.scenarios.night
        return {
            "strip_states": [dict(state) for state in self.strip_states],
            "strip_names": list(self.strip_names),
            "ble_names": dict(self.ble_names),
            "target": self.target,
            "target_mac": self.target_mac,
            "port": self.port,
            "baud": self.baud,
            "scenarios": {
                "motion": {
                    "enabled": bool(motion.enabled),
                    "total_time": motion.total_time,
                    "target": int(motion.target),
                    "s1_fade": motion.s1_fade,
                    "s1_color": list(motion.s1_color),
                    "s2_fade": motion.s2_fade,
                    "s2_color": list(motion.s2_color),
                },
                "night": {
                    "enabled": bool(night.enabled),
                    "start": night.start,
                    "end": night.end,
                    "target": int(night.target),
                    "color": list(night.color),
                    "bright": night.bright,
                },
            },
        }

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> AppConfig:
        """Собирает конфиг из JSON-словаря, отбрасывая некорректные поля."""
        defaults = cls()
        if not isinstance(data, Mapping):
            return defaults

        raw_states = data.get("strip_states")
        if (
            isinstance(raw_states, list)
            and len(raw_states) >= 2
            and all(isinstance(state, dict) for state in raw_states)
        ):
            strip_states = [dict(state) for state in raw_states]
        else:
            strip_states = [dict(state) for state in defaults.strip_states]

        raw_port = data.get("port")
        port = (
            raw_port.strip()
            if isinstance(raw_port, str) and raw_port.strip()
            else defaults.port
        )

        raw_baud = data.get("baud")
        baud = raw_baud if isinstance(raw_baud, int) and raw_baud > 0 else defaults.baud

        return cls(
            strip_states=strip_states,
            strip_names=_clean_names(data.get("strip_names"), defaults.strip_names),
            ble_names=_clean_ble_names(data.get("ble_names")),
            target=_as_int(data.get("target"), defaults.target),
            target_mac=_clean_mac(data.get("target_mac")),
            port=port,
            baud=baud,
            scenarios=_scenarios_from(data.get("scenarios"), defaults.scenarios),
        )


def load(path: str | Path = CONFIG_FILE) -> AppConfig:
    """Читает конфиг; нет файла или битый JSON — значения по умолчанию."""
    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return AppConfig()
    return AppConfig.from_mapping(data)


def save(cfg: AppConfig, path: str | Path = CONFIG_FILE) -> None:
    """Пишет конфиг в UTF-8 JSON; ошибки ввода-вывода молча игнорируются."""
    try:
        with open(path, "w", encoding="utf-8") as file:
            json.dump(cfg.to_mapping(), file, indent=2, ensure_ascii=False)
    except (OSError, TypeError, ValueError):
        pass
