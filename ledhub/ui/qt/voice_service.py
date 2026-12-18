"""Сервис голоса Qt: жизненный цикл Vosk-worker и сигналы в GUI-поток."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal

from ...voice import model_manager, recognition


class VoiceService(QObject):
    """Владеет одним VoiceWorker и не даёт ему трогать виджеты напрямую."""

    text = Signal(str, bool)
    status = Signal(str)
    error = Signal(str)

    def __init__(
        self,
        gate: Callable[[str, bool], bool],
        model_path: str | Path | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._gate = gate
        self._model_path = model_path
        self._worker: recognition.VoiceWorker | None = None
        self._active = False

    @property
    def running(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        path = recognition.find_model_path(self._model_path)
        if path is None:
            self.error.emit(
                "Модель Vosk не найдена. Нажмите микрофон ещё раз, чтобы "
                "скачать её, или скачайте вручную: "
                f"{model_manager.OFFICIAL_MODELS_PAGE} "
                f"(распакуйте в {model_manager.model_dir()}) "
                "или задайте LEDHUB_VOSK_MODEL."
            )
            return False
        self._active = True
        worker = recognition.VoiceWorker(
            path,
            self._on_text,
            self._on_status,
            self._on_error,
            gate=self._gate,
        )
        self._worker = worker
        worker.start()
        return True

    def stop(self, wait_sec: float = 0.5) -> None:
        self._active = False
        worker = self._worker
        if worker is None:
            return
        worker.stop()
        worker.join(timeout=wait_sec)
        if worker.is_alive():
            self._worker = worker
        elif self._worker is worker:
            self._worker = None

    def _on_text(self, text: str, is_final: bool) -> None:
        if self._active:
            self.text.emit(text, is_final)

    def _on_status(self, message: str) -> None:
        if self._active:
            self.status.emit(message)

    def _on_error(self, message: str) -> None:
        if self._active:
            self.error.emit(message)
