"""Мост serial-потока в Qt-сигналы.

SerialLink вызывает колбэки из рабочего потока. Сигналы QObject доставляются
в поток GUI автоматически (queued connection), поэтому UI не трогаем напрямую.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ...hardware.link import LinkState
from ...hardware.protocol import BoardEvent


class LinkBridge(QObject):
    board_event = Signal(object)
    link_state = Signal(object)
    log_message = Signal(str)

    def on_event(self, event: BoardEvent) -> None:
        self.board_event.emit(event)

    def on_state(self, state: LinkState) -> None:
        self.link_state.emit(state)

    def on_log(self, message: str) -> None:
        self.log_message.emit(message)
