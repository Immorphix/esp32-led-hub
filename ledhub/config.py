"""Конфигурация приложения: разбор и запись led_hub_config.json.

Чистый слой без UI: frozen dataclasses описывают снимок настроек, mapping —
его JSON-представление. Битый файл, неверные поля и ошибки ввода-вывода молча
игнорируются, остаются значения по умолчанию.
"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

CONFIG_FILE = "led_hub_config.json"

RGB = tuple[int, int, int]

SCENARIO_KINDS = ("color", "brightness", "power", "pause", "blink")
MAX_SCENARIO_STEPS = 32
MAX_CUSTOM_SCENARIOS = 50
MAX_SCENARIO_TARGETS = 8
MAX_BUILTIN_TARGETS = 32

DEFAULT_STRIP_STATES: list[dict[str, Any]] = [
    {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
    {"r": 255, "g": 190, "b": 110, "power": True, "bright": 100, "cct": 30},
]
DEFAULT_STRIP_NAMES: list[str] = ["Лента 1", "Лента 2"]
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
    targets: tuple[str, ...] = ()


@dataclass(frozen=True)
class NightScene:
    """Ночной сценарий: окно времени, цвет и яркость."""

    enabled: bool = True
    start: str = "23:00"
    end: str = "07:00"
    target: int = 1
    color: RGB = (255, 40, 0)
    bright: int = 5
    targets: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scenarios:
    """Оба автоматических сценария."""

    motion: MotionScene = field(default_factory=MotionScene)
    night: NightScene = field(default_factory=NightScene)


@dataclass(frozen=True)
class ScenarioStep:
    """Один шаг пользовательского сценария."""

    kind: str = "color"  # color | brightness | power | pause | blink
    rgb: RGB = (255, 190, 110)
    bright: int = 100
    power: bool = True
    duration_sec: float = 2.0
    transition_sec: float = 0.0
    count: int = 3
    period_sec: float = 0.5


@dataclass(frozen=True)
class UserScenario:
    """Пользовательский сценарий: цель, повтор и шаги."""

    id: str = field(default_factory=lambda: uuid4().hex)
    name: str = "Мой сценарий"
    targets: tuple[str, ...] = ("all",)
    repeat_forever: bool = False
    repeat_count: int = 1
    steps: tuple[ScenarioStep, ...] = ()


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


def _as_seconds(value: Any, default: float, minimum: float, maximum: float) -> float:
    """Секунды с округлением до 0.1, конечные и в пределах [minimum, maximum]."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return round(default, 1)
    if not math.isfinite(result):
        return round(default, 1)
    result = max(minimum, min(maximum, result))
    return round(result, 1)


def _as_bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _clean_target(value: Any) -> str | None:
    """Цель сценария: all, mac:<mac>, node:<N>:<S>."""
    if not isinstance(value, str):
        return None
    raw = value.strip().lower()
    if raw == "all":
        return "all"
    if raw.startswith("mac:"):
        mac = _clean_mac(raw[4:])
        return f"mac:{mac}" if mac else None
    if raw.startswith("node:"):
        parts = raw.split(":")
        if len(parts) == 3:
            try:
                node_id = int(parts[1])
                strip_id = int(parts[2])
            except ValueError:
                return None
            if 1 <= node_id <= 8 and 1 <= strip_id <= 4:
                return f"node:{node_id}:{strip_id}"
    return None


def _scene_targets_from(raw: Any) -> tuple[str, ...]:
    """Явные цели встроенного сценария; пусто/мусор -> () (легаси-режим по target)."""
    if not isinstance(raw, (list, tuple)):
        return ()
    result: list[str] = []
    for item in raw:
        target = _clean_target(item)
        if target is None:
            continue
        if target == "all":
            return ("all",)
        if target not in result and len(result) < MAX_BUILTIN_TARGETS:
            result.append(target)
    return tuple(result)


def _step_from(raw: Any) -> ScenarioStep | None:
    """Разбирает шаг; неизвестный kind или не mapping -> None."""
    if not isinstance(raw, Mapping):
        return None
    kind = raw.get("kind")
    if kind not in SCENARIO_KINDS:
        return None
    base = ScenarioStep()
    rgb = _as_color(raw.get("rgb"), base.rgb)
    bright = max(0, min(100, _as_int(raw.get("bright"), base.bright)))
    power = _as_bool(raw.get("power"), base.power)
    count = max(1, min(20, _as_int(raw.get("count"), base.count)))
    period_sec = _as_seconds(raw.get("period_sec"), base.period_sec, 0.1, 10.0)
    duration_sec = _as_seconds(raw.get("duration_sec"), base.duration_sec, 0.1, 600.0)
    if kind == "blink":
        duration_sec = max(0.1, min(600.0, round(count * period_sec, 1)))
    transition_sec = _as_seconds(raw.get("transition_sec"), base.transition_sec, 0.0, duration_sec)
    if kind in ("pause", "blink"):
        transition_sec = 0.0
    return ScenarioStep(
        kind=kind,
        rgb=rgb,
        bright=bright,
        power=power,
        duration_sec=duration_sec,
        transition_sec=transition_sec,
        count=count,
        period_sec=period_sec,
    )


def _user_scenario_from(raw: Any, used_ids: set[str] | None = None) -> UserScenario | None:
    """Разбирает пользовательский сценарий; без валидных шагов -> None."""
    if not isinstance(raw, Mapping):
        return None
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list):
        return None
    steps: list[ScenarioStep] = []
    for item in raw_steps:
        step = _step_from(item)
        if step is not None:
            steps.append(step)
        if len(steps) >= MAX_SCENARIO_STEPS:
            break
    if not steps:
        return None
    raw_id = raw.get("id")
    scenario_id = raw_id.strip() if isinstance(raw_id, str) else ""
    valid_id = bool(scenario_id) and len(scenario_id) <= 64 and all(
        ch.isalnum() or ch in "-_" for ch in scenario_id
    )
    if not valid_id or (used_ids is not None and scenario_id in used_ids):
        scenario_id = uuid4().hex
    if used_ids is not None:
        used_ids.add(scenario_id)
    raw_name = raw.get("name")
    name = " ".join(raw_name.split())[:32] if isinstance(raw_name, str) else ""
    if not name:
        name = "Мой сценарий"
    raw_targets = raw.get("targets")
    targets: list[str] = []
    if isinstance(raw_targets, (list, tuple)):
        for item in raw_targets:
            target = _clean_target(item)
            if target is not None and target not in targets:
                targets.append(target)
            if len(targets) >= MAX_SCENARIO_TARGETS:
                break
    if not targets or "all" in targets:
        targets = ["all"]
    return UserScenario(
        id=scenario_id,
        name=name,
        targets=tuple(targets),
        repeat_forever=_as_bool(raw.get("repeat_forever"), False),
        repeat_count=max(1, min(999, _as_int(raw.get("repeat_count"), 1))),
        steps=tuple(steps),
    )


def _custom_scenarios_from(raw: Any) -> list[UserScenario]:
    if not isinstance(raw, list):
        return []
    result: list[UserScenario] = []
    used_ids: set[str] = set()
    for item in raw:
        scenario = _user_scenario_from(item, used_ids)
        if scenario is not None:
            result.append(scenario)
        if len(result) >= MAX_CUSTOM_SCENARIOS:
            break
    return result


def _step_mapping(step: ScenarioStep) -> dict[str, Any]:
    return {
        "kind": step.kind,
        "rgb": list(step.rgb),
        "bright": int(step.bright),
        "power": bool(step.power),
        "duration_sec": float(step.duration_sec),
        "transition_sec": float(step.transition_sec),
        "count": int(step.count),
        "period_sec": float(step.period_sec),
    }


def _scenario_mapping(scenario: UserScenario) -> dict[str, Any]:
    return {
        "id": scenario.id,
        "name": scenario.name,
        "targets": list(scenario.targets),
        "repeat_forever": bool(scenario.repeat_forever),
        "repeat_count": int(scenario.repeat_count),
        "steps": [_step_mapping(step) for step in scenario.steps],
    }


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
        targets=_scene_targets_from(raw.get("targets")),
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
        targets=_scene_targets_from(raw.get("targets")),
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
    custom_scenarios: list[UserScenario] = field(default_factory=list)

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
                    "targets": list(motion.targets),
                },
                "night": {
                    "enabled": bool(night.enabled),
                    "start": night.start,
                    "end": night.end,
                    "target": int(night.target),
                    "color": list(night.color),
                    "bright": night.bright,
                    "targets": list(night.targets),
                },
            },
            "custom_scenarios": [_scenario_mapping(scenario) for scenario in self.custom_scenarios],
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
            custom_scenarios=_custom_scenarios_from(data.get("custom_scenarios")),
        )


def _backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load(path: str | Path = CONFIG_FILE) -> AppConfig:
    """Читает конфиг; при битом основном файле пробует .bak, иначе defaults."""
    target = Path(path)
    for candidate in (target, _backup_path(target)):
        try:
            data = _read_json(candidate)
        except (OSError, ValueError):
            continue
        return AppConfig.from_mapping(data)
    return AppConfig()


def save(cfg: AppConfig, path: str | Path = CONFIG_FILE) -> None:
    """Атомарно пишет UTF-8 JSON и сохраняет предыдущую версию в .bak."""
    target = Path(path)
    backup = _backup_path(target)
    tmp_name: str | None = None
    try:
        payload = json.dumps(cfg.to_mapping(), indent=2, ensure_ascii=False)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            backup_tmp = backup.with_name(backup.name + f".{os.getpid()}.tmp")
            try:
                with target.open("rb") as src, backup_tmp.open("wb") as dst:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        dst.write(chunk)
                os.replace(backup_tmp, backup)
            except OSError:
                pass
            finally:
                try:
                    backup_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        fd, tmp_name = tempfile.mkstemp(
            prefix=target.name + ".", suffix=".tmp", dir=target.parent
        )
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp_name, target)
        tmp_name = None
    except (OSError, TypeError, ValueError):
        pass
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def default_config_path() -> Path:
    """Путь led_hub_config.json: для frozen-exe рядом с exe или в LocalAppData, для исходников — CWD."""
    if not getattr(sys, "frozen", False):
        return Path(CONFIG_FILE)
    exe_dir = Path(sys.executable).resolve().parent
    candidate = exe_dir / CONFIG_FILE
    if candidate.exists():
        return candidate
    probe = exe_dir / f".ledhub_write_test_{os.getpid()}"
    try:
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError:
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) / "LEDHub" if local_appdata else Path.home() / ".ledhub"
        try:
            base.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        return base / CONFIG_FILE
    return candidate
