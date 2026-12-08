"""Слой приложения: превращает намерения в команды протокола.

Не знает ни про Tk/Qt, ни про serial: работает через любой объект с методом
`send(str) -> bool`. Состояние лент хранит у себя, чтобы UI и голос видели
одну и ту же картину.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Protocol

from .config import AppConfig
from .domain import scenes, strips
from .hardware import protocol
from .voice import nlu

RGB = tuple[int, int, int]


class Sender(Protocol):
    def send(self, command: str) -> bool: ...


@dataclass
class OnlineState:
    strip1: bool = False
    strip2: bool = False

    def as_list(self) -> list[bool]:
        return [self.strip1, self.strip2]

    def set(self, index: int, value: bool) -> None:
        if index == 1:
            self.strip1 = value
        elif index == 2:
            self.strip2 = value


class LedHubApp:
    def __init__(
        self,
        sender: Sender,
        config: AppConfig | None = None,
        log: Callable[[str], None] | None = None,
    ) -> None:
        self.sender = sender
        self.config = config or AppConfig()
        self.log = log or (lambda _message: None)
        self.strips: list[strips.StripState] = [
            strips.StripState.from_dict(state) for state in self.config.strip_states[:2]
        ]
        self.online = OnlineState()
        self.last_command = ""

    # ---------- базовые команды ----------

    @staticmethod
    def prefix(target: int) -> str:
        return "" if target == 0 else f"{target} "

    def set_power(self, target: int, on: bool) -> bool:
        ok = True
        for index in self._targets(target):
            self.strips[index - 1] = self.strips[index - 1].with_power(on)
            ok = self.sender.send(f"{index} " + ("on" if on else "off")) and ok
        return ok

    def set_color(self, target: int, rgb: RGB) -> bool:
        ok = True
        for index in self._targets(target):
            state = self.strips[index - 1].with_rgb(rgb)
            self.strips[index - 1] = state
            ok = self.sender.send(f"{index} rgb {rgb[0]} {rgb[1]} {rgb[2]}") and ok
        return ok

    def set_brightness(self, target: int, value: int) -> bool:
        value = max(0, min(100, int(value)))
        ok = True
        for index in self._targets(target):
            self.strips[index - 1] = self.strips[index - 1].with_bright(value)
            ok = self.sender.send(f"{index} bri {value}") and ok
        return ok

    def request_status(self) -> bool:
        return self.sender.send("status")

    # ---------- реакция на события платы ----------

    def handle_event(self, event: protocol.BoardEvent) -> None:
        if event.kind == "status":
            self.online.strip1 = event.strip1_online
            self.online.strip2 = event.strip2_online
        elif event.kind == "button_on":
            self.strips = [state.with_power(True) for state in self.strips]
        elif event.kind == "button_off":
            self.strips = [state.with_power(False) for state in self.strips]

    # ---------- голос ----------

    def apply_voice(
        self,
        command: nlu.VoiceCommand,
        animation_handler: Callable[[int, nlu.Action], bool] | None = None,
    ) -> bool:
        """Применяет команду; fade/cycle можно отдать UI-таймеру."""
        self.last_command = command.text
        ok = True
        for action in command.actions:
            if animation_handler is not None and action.kind in ("fade", "cycle"):
                ok = animation_handler(command.target, action) and ok
            else:
                ok = self._apply_action(command.target, action) and ok
        return ok

    def _apply_action(self, target: int, action: nlu.Action) -> bool:
        if action.kind == "power_on":
            return self.set_power(target, True)
        if action.kind == "power_off":
            return self.set_power(target, False)
        if action.kind == "brightness":
            return self.set_brightness(target, action.params["value"])
        if action.kind == "color":
            return self.set_color(target, action.params["rgb"])
        # fade/cycle требуют таймера — их исполняет UI, здесь только фиксируем намерение.
        if action.kind == "fade":
            rgb = action.params.get("rgb") or self.strips[0].rgb
            self.set_power(target, True)
            return self.set_color(target, rgb)
        if action.kind == "cycle":
            self.set_power(target, True)
            return self.set_color(target, action.params.get("c1", (255, 190, 110)))
        return True

    # ---------- сценарии ----------

    def night_action(self, now_hhmm: str) -> scenes.NightAction | None:
        night = self.config.scenarios.night
        if not night.enabled:
            return None
        try:
            hour, minute = (int(part) for part in now_hhmm.split(":"))
        except ValueError:
            return None
        from datetime import time as clock_time

        if not scenes.is_night_time(clock_time(hour, minute), night.start, night.end):
            return None
        return scenes.plan_night_action(night.target, night.color, night.bright)

    def apply_night(self, action: scenes.NightAction) -> None:
        for prefix in action.prefixes:
            self.sender.send(f"{prefix} on")
            self.sender.send(f"{prefix} bri {action.bright}")
            self.sender.send(f"{prefix} rgb {action.rgb[0]} {action.rgb[1]} {action.rgb[2]}")

    # ---------- служебное ----------

    def _targets(self, target: int) -> Iterable[int]:
        if target == 0:
            return (1, 2)
        return (1,) if target == 1 else (2,)

    def snapshot(self) -> AppConfig:
        """Конфиг с актуальным состоянием лент — для сохранения на диск."""
        states = [state.to_dict() for state in self.strips]
        return AppConfig(
            strip_states=states,
            strip_names=list(self.config.strip_names),
            ble_names=dict(self.config.ble_names),
            target=self.config.target,
            port=self.config.port,
            baud=self.config.baud,
            scenarios=self.config.scenarios,
        )
