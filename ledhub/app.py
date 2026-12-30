"""Слой приложения: превращает намерения в команды протокола.

Не знает ни про Tk/Qt, ни про serial: работает через любой объект с методом
`send(str) -> bool`. Состояние лент хранит у себя, чтобы UI и голос видели
одну и ту же картину.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Callable, Iterable, Protocol

from .config import AppConfig
from .domain import scenes, strips
from .domain.targets import resolve_targets
from .hardware import protocol
from .voice import nlu

RGB = tuple[int, int, int]
ZERO_MAC = "00:00:00:00:00:00"


@dataclass(frozen=True)
class StripSlot:
    """Реальная лента: узел, номер выхода, MAC и последнее состояние."""

    node: int
    strip: int
    mac: str = ""
    online: bool = False
    node_online: bool = False
    node_mac: str = ""
    power: bool = False
    bright: int = 100
    rgb: RGB = (255, 190, 110)

    @property
    def command_prefix(self) -> str:
        """Адресация конкретной ленты: «node 1 2 » + команда."""
        return f"node {self.node} {self.strip} "

    def state(self) -> strips.StripState:
        return strips.StripState(
            r=self.rgb[0],
            g=self.rgb[1],
            b=self.rgb[2],
            power=self.power,
            bright=self.bright,
        )

    def with_state(self, state: strips.StripState) -> StripSlot:
        return replace(
            self,
            power=state.power,
            bright=state.bright,
            rgb=state.rgb,
        )


class Sender(Protocol):
    def send(self, command: str) -> bool: ...


@dataclass
class OnlineState:
    strip1: bool = False
    strip2: bool = False

    def set(self, index: int, value: bool) -> None:
        if index == 1:
            self.strip1 = value
        elif index == 2:
            self.strip2 = value


class LedHubApp:
    def __init__(self, sender: Sender, config: AppConfig | None = None) -> None:
        self.sender = sender
        self.config = config or AppConfig()
        self.strips: list[strips.StripState] = [
            strips.StripState.from_dict(state) for state in self.config.strip_states
        ]
        self.online = OnlineState()
        self.slots: list[StripSlot] = []

    # ---------- базовые команды ----------

    @staticmethod
    def prefix(target: int) -> str:
        return "" if target == 0 else f"{target} "

    def _update_all_slots(self, update) -> None:
        for index in self._targets(0):
            self._store_state(index, update(self.slot_state(index)))

    def set_power(self, target: int, on: bool) -> bool:
        command = "on" if on else "off"
        if target == 0 and self.slots:
            # Одна широковещательная команда шлюзу вместо команды каждой ленте:
            # шлюз рассылает её всем online-узлам, узел применяет ко всем лентам.
            self._update_all_slots(lambda state: state.with_power(on))
            return self.sender.send(command)
        ok = True
        for index in self._targets(target):
            state = self.slot_state(index).with_power(on)
            self._store_state(index, state)
            command = f"{self.target_prefix(index)}{'on' if on else 'off'}"
            ok = self.sender.send(command) and ok
        return ok

    def set_color(self, target: int, rgb: RGB) -> bool:
        if target == 0 and self.slots:
            self._update_all_slots(lambda state: state.with_rgb(rgb))
            return self.sender.send(f"rgb {rgb[0]} {rgb[1]} {rgb[2]}")
        ok = True
        for index in self._targets(target):
            state = self.slot_state(index).with_rgb(rgb)
            self._store_state(index, state)
            command = f"{self.target_prefix(index)}rgb {rgb[0]} {rgb[1]} {rgb[2]}"
            ok = self.sender.send(command) and ok
        return ok

    def set_brightness(self, target: int, value: int) -> bool:
        value = max(0, min(100, int(value)))
        if target == 0 and self.slots:
            self._update_all_slots(lambda state: state.with_bright(value))
            return self.sender.send(f"bri {value}")
        ok = True
        for index in self._targets(target):
            state = self.slot_state(index).with_bright(value)
            self._store_state(index, state)
            ok = self.sender.send(f"{self.target_prefix(index)}bri {value}") and ok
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

    # ---------- ленты и их адресация ----------

    def update_nodes(self, nodes: Iterable[object]) -> list[StripSlot]:
        """Собирает реальные ленты из nodes[] ответа status json шлюза."""
        slots: list[StripSlot] = []
        for node in nodes or ():
            if not isinstance(node, Mapping):
                continue
            try:
                node_id = int(node.get("id", 0))
            except (TypeError, ValueError):
                continue
            node_mac = str(node.get("mac", ""))
            node_online = bool(node.get("online"))
            payload = node.get("strips")
            if not isinstance(payload, list):
                continue
            for raw in payload:
                slot = _slot_from_json(node_id, raw, node_mac, node_online)
                if slot is not None:
                    slots.append(slot)
        return self._set_slots(slots)

    def update_strips(self, payload: Iterable[object], node: int = 1) -> list[StripSlot]:
        """То же для прямого подключения к узлу: strips[] без nodes[]."""
        slots = [
            slot
            for raw in payload or ()
            if (slot := _slot_from_json(node, raw, "", True)) is not None
        ]
        return self._set_slots(slots)

    def _set_slots(self, slots: list[StripSlot]) -> list[StripSlot]:
        slots.sort(key=lambda slot: (slot.node, slot.strip))
        self.slots = slots
        if slots:
            self.strips = [slot.state() for slot in slots]
        self._restore_target()
        return slots

    def _restore_target(self) -> None:
        mac = (self.config.target_mac or "").lower()
        if mac:
            for index, slot in enumerate(self.slots, start=1):
                if slot.mac == mac:
                    if self.config.target != index:
                        self.config = replace(self.config, target=index)
                    return
        if self.slots and self.config.target > len(self.slots):
            self.config = replace(self.config, target=0)

    def slot_state(self, target: int) -> strips.StripState:
        """Состояние выбранной ленты (для слайдеров) или первой по умолчанию."""
        if 0 < target <= len(self.slots):
            return self.slots[target - 1].state()
        if 1 <= target <= len(self.strips):
            return self.strips[target - 1]
        return self.strips[0]

    def _store_state(self, target: int, state: strips.StripState) -> None:
        if 0 < target <= len(self.slots):
            self.slots[target - 1] = self.slots[target - 1].with_state(state)
            if 1 <= target <= len(self.strips):
                self.strips[target - 1] = state
            return
        if 1 <= target <= len(self.strips):
            self.strips[target - 1] = state

    def target_prefix(self, target: int) -> str:
        """«node N S » для конкретной ленты; «» или «N » — легаси-адресация."""
        if target <= 0:
            return ""
        if target <= len(self.slots):
            return self.slots[target - 1].command_prefix
        return f"{target} "

    # ---------- голос ----------

    def apply_voice(
        self,
        command: nlu.VoiceCommand,
        animation_handler: Callable[[int, nlu.Action], bool] | None = None,
    ) -> bool:
        """Применяет команду; fade/cycle можно отдать UI-таймеру."""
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
            rgb = action.params.get("rgb") or self.slot_state(target or 1).rgb
            self.set_power(target, True)
            return self.set_color(target, rgb)
        if action.kind == "cycle":
            self.set_power(target, True)
            return self.set_color(target, action.params.get("c1") or self.slot_state(target or 1).rgb)
        return True

    # ---------- сценарии ----------

    def night_action(self, now_hhmm: str) -> scenes.NightAction | None:
        night = self.config.scenarios.night
        if not night.enabled:
            return None
        from datetime import time as clock_time

        try:
            hour, minute = (int(part) for part in now_hhmm.split(":"))
            moment = clock_time(hour, minute)
        except ValueError:
            return None
        if not scenes.is_night_time(moment, night.start, night.end):
            return None
        if night.targets:
            indices = resolve_targets(self.slots, night.targets)
            if not indices:
                return None
            return scenes.plan_night_slots(indices, night.color, night.bright)
        return scenes.plan_night_action(night.target, night.color, night.bright)

    def apply_night(self, action: scenes.NightAction) -> None:
        if action.slots:
            for index in action.slots:
                self.set_power(index, True)
                self.set_brightness(index, action.bright)
                self.set_color(index, action.rgb)
            return
        for prefix in action.prefixes:
            self.sender.send(f"{prefix} on")
            self.sender.send(f"{prefix} bri {action.bright}")
            self.sender.send(f"{prefix} rgb {action.rgb[0]} {action.rgb[1]} {action.rgb[2]}")

    # ---------- служебное ----------

    def _targets(self, target: int) -> Iterable[int]:
        if target == 0:
            if self.slots:
                return tuple(range(1, len(self.slots) + 1))
            return (1, 2)
        return (target,)

    def snapshot(self) -> AppConfig:
        """Конфиг с актуальным состоянием лент — для сохранения на диск."""
        states = [state.to_dict() for state in self.strips]
        return AppConfig(
            strip_states=states,
            strip_names=list(self.config.strip_names),
            ble_names=dict(self.config.ble_names),
            target=self.config.target,
            target_mac=self.config.target_mac,
            port=self.config.port,
            baud=self.config.baud,
            scenarios=self.config.scenarios,
            custom_scenarios=list(self.config.custom_scenarios),
        )


def _channel(value: object, default: int) -> int:
    try:
        return max(0, min(255, int(value)))
    except (TypeError, ValueError):
        return default


def _slot_from_json(
    node_id: int, raw: object, node_mac: str, node_online: bool
) -> StripSlot | None:
    if not isinstance(raw, Mapping):
        return None
    try:
        strip_id = int(raw.get("id", 0))
    except (TypeError, ValueError):
        return None
    if not 1 <= strip_id <= 8:
        return None
    mac = str(raw.get("bleMac") or raw.get("mac") or "").strip().lower()
    if mac == ZERO_MAC:
        mac = ""
    return StripSlot(
        node=node_id,
        strip=strip_id,
        mac=mac,
        node_mac=node_mac,
        online=node_online and bool(raw.get("ble")),
        node_online=node_online,
        power=bool(raw.get("power")),
        bright=_channel(raw.get("bright", 100), 100),
        rgb=(
            _channel(raw.get("r", 255), 255),
            _channel(raw.get("g", 190), 190),
            _channel(raw.get("b", 110), 110),
        ),
    )
