"""QTimer-анимации fade/cycle/motion поверх LedHubApp."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal

from ...config import UserScenario
from ...domain import animations
from ...domain import scenario_player, strips
from ...voice import nlu

TICK_MS = 100
DEFAULT_FADE_SEC = 10
DEFAULT_CYCLE_SEC = 10
WARM = (255, 190, 110)
WHITE = (255, 255, 255)


class AnimationController(QObject):
    """Одна активная анимация; ручная команда или голос её отменяют."""

    changed = Signal(str)
    finished = Signal(str)
    progress = Signal(int, int, int, int)

    def __init__(self, app, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._frames = None
        self._kind = ""
        self._target = 0
        self.last_error = ""
        self._scenario_slots: list[int] = []
        self._scenario_dry_run = False
        self._scenario_elapsed_ms = 0
        self._scenario_total_ms = 0
        self._scenario_step_count = 0
        self._scenario_state: dict[int, tuple[tuple[int, int, int], int, bool]] = {}

    @property
    def active(self) -> bool:
        return self._frames is not None

    def start_action(self, target: int, action: nlu.Action) -> bool:
        if action.kind == "fade":
            return self.start_fade(
                target,
                action.params.get("rgb"),
                int(action.params.get("duration", DEFAULT_FADE_SEC)),
            )
        if action.kind == "cycle":
            return self.start_cycle(
                target,
                action.params.get("c1", WARM),
                action.params.get("c2", WHITE),
                int(action.params.get("duration", DEFAULT_CYCLE_SEC)),
            )
        return False

    def start_fade(self, target: int, rgb=None, duration_sec: int = DEFAULT_FADE_SEC) -> bool:
        self.cancel()
        state = self.app.slot_state(target or 1)
        base = tuple(rgb) if rgb is not None else state.rgb
        self.app.set_power(target, True)
        self.app.set_color(target, base)
        self._frames = animations.fade_out_frames(max(1, int(duration_sec)))
        self._begin("fade", target, f"Затухание {max(1, int(duration_sec))} с")
        return True

    def start_cycle(
        self,
        target: int,
        color1=WARM,
        color2=WHITE,
        duration_sec: int = DEFAULT_CYCLE_SEC,
    ) -> bool:
        self.cancel()
        self.app.set_power(target, True)
        self._frames = animations.cycle_frames(
            tuple(color1), tuple(color2), max(1, int(duration_sec))
        )
        self._begin("cycle", target, "Перелив")
        return True

    def start_motion(self) -> bool:
        scene = self.app.config.scenarios.motion
        if not scene.enabled:
            return False
        self.cancel()
        self.app.set_power(scene.target, True)
        self._frames = animations.motion_frames(
            scene.total_time,
            scene.s1_fade,
            scene.s1_color,
            scene.s2_fade,
            scene.s2_color,
        )
        self._begin("motion", scene.target, "Сценарий движения")
        return True

    def start_scenario(self, scenario: UserScenario, dry_run: bool = False) -> bool:
        """Запускает пользовательский сценарий; dry_run не шлёт команды."""
        self.last_error = ""
        if not scenario.steps:
            self.last_error = "В сценарии нет шагов"
            return False
        slots = getattr(self.app, "slots", None) or []
        targets: list[int] = []

        def _add(index: int) -> None:
            if index not in targets:
                targets.append(index)

        for target in scenario.targets:
            if target == "all":
                for index, slot in enumerate(slots, start=1):
                    if slot.node_online:
                        _add(index)
            elif target.startswith("mac:"):
                mac = target[4:].lower()
                for index, slot in enumerate(slots, start=1):
                    if slot.mac.lower() == mac and slot.node_online:
                        _add(index)
            elif target.startswith("node:"):
                parts = target.split(":")
                if len(parts) != 3:
                    continue
                try:
                    node_id = int(parts[1])
                    strip_id = int(parts[2])
                except ValueError:
                    continue
                for index, slot in enumerate(slots, start=1):
                    if (
                        slot.node == node_id
                        and slot.strip == strip_id
                        and slot.node_online
                    ):
                        _add(index)

        initial_states = []
        if targets:
            initial_states = [self.app.slot_state(index) for index in targets]
        elif dry_run:
            initial_states = [strips.StripState()]
        else:
            self.last_error = "Нет доступных лент для сценария"
            return False

        self.cancel()
        self._scenario_slots = list(targets)
        self._scenario_dry_run = dry_run
        self._scenario_elapsed_ms = 0
        sec = scenario_player.total_duration(scenario)
        self._scenario_total_ms = 0 if sec is None else int(round(sec * 1000))
        self._scenario_step_count = len(scenario.steps)
        self._scenario_state = {
            index: (state.rgb, state.bright, state.power)
            for index, state in zip(targets, initial_states)
        }
        self._frames = scenario_player.scenario_frames(scenario, initial_states)
        self._kind = "scenario"
        self._target = 0
        self.changed.emit(f"Сценарий: {scenario.name}")
        self._timer.start()
        self.progress.emit(1, self._scenario_step_count, 0, self._scenario_total_ms)
        return True

    def cancel(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self._frames = None
        self._kind = ""
        self._target = 0
        self._scenario_slots = []
        self._scenario_dry_run = False
        self._scenario_elapsed_ms = 0
        self._scenario_total_ms = 0
        self._scenario_step_count = 0
        self._scenario_state = {}

    def _begin(self, kind: str, target: int, message: str) -> None:
        self._kind = kind
        self._target = target
        self.changed.emit(message)
        self._timer.start()

    def _tick(self) -> None:
        if self._frames is None:
            self.cancel()
            return
        try:
            frame = next(self._frames)
        except StopIteration:
            self._finish()
            return
        if isinstance(frame, scenario_player.ScenarioFrame):
            self._tick_scenario(frame)
            return
        if isinstance(frame, animations.MotionFrame):
            for index, strip_frame in ((1, frame.strip1), (2, frame.strip2)):
                if self._target in (0, index):
                    self._apply(index, strip_frame)
        else:
            self._apply(self._target, frame)

    def _apply(self, target: int, frame: animations.Frame) -> None:
        if frame.rgb is not None:
            self.app.set_color(target, frame.rgb)
        if frame.bright is not None:
            self.app.set_brightness(target, frame.bright)
        if frame.power is False:
            self.app.set_power(target, False)

    def _tick_scenario(self, frame: scenario_player.ScenarioFrame) -> None:
        if not self._scenario_dry_run:
            for index, strip_frame in zip(self._scenario_slots, frame.frames):
                self._apply_scenario_frame(index, strip_frame)
        self._scenario_elapsed_ms += scenario_player.TICK_MS
        self.progress.emit(
            frame.step_index + 1,
            frame.step_count,
            self._scenario_elapsed_ms,
            self._scenario_total_ms,
        )

    def _apply_scenario_frame(self, slot_index: int, frame: animations.Frame) -> None:
        rgb, bright, power = self._scenario_state.get(slot_index, (None, None, None))
        if frame.power is True and power is not True:
            self.app.set_power(slot_index, True)
            power = True
        if frame.rgb is not None and frame.rgb != rgb:
            self.app.set_color(slot_index, frame.rgb)
            rgb = frame.rgb
        if frame.bright is not None and frame.bright != bright:
            self.app.set_brightness(slot_index, frame.bright)
            bright = frame.bright
        if frame.power is False and power is not False:
            self.app.set_power(slot_index, False)
            power = False
        self._scenario_state[slot_index] = (rgb, bright, power)

    def _finish(self) -> None:
        kind = self._kind
        self.cancel()
        self.finished.emit(kind)
