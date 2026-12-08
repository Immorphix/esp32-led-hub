"""QTimer-анимации fade/cycle/motion поверх LedHubApp."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal

from ...domain import animations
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

    def __init__(self, app, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._frames = None
        self._kind = ""
        self._target = 0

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
        state = self.app.strips[(target or 1) - 1]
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

    def cancel(self) -> None:
        if self._timer.isActive():
            self._timer.stop()
        self._frames = None
        self._kind = ""
        self._target = 0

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

    def _finish(self) -> None:
        kind = self._kind
        self.cancel()
        self.finished.emit(kind)
