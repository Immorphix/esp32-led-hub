"""Живое распознавание речи через Vosk и PyAudio.

Модуль не зависит от Qt: worker — обычный daemon-поток с callbacks.
UI-слой подписывается через QObject-мост и получает сигналы в GUI-потоке.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Protocol, TypeAlias

from .model_manager import is_model_installed, models_root

SAMPLE_RATE = 16000
CHANNELS = 1
BUFFER_FRAMES = 8000
READ_FRAMES = 4000
STABLE_PARTIAL_SEC = 1.0
DEFAULT_MODEL_NAME = "vosk-model-small-ru-0.22"

TextCallback: TypeAlias = Callable[[str, bool], None]
StatusCallback: TypeAlias = Callable[[str], None]
GateCallback: TypeAlias = Callable[[str, bool], bool]


class Recognizer(Protocol):
    def AcceptWaveform(self, data: bytes) -> bool: ...
    def Result(self) -> str: ...
    def PartialResult(self) -> str: ...


class AudioStream(Protocol):
    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes: ...
    def stop_stream(self) -> None: ...


Cleanup: TypeAlias = Callable[[], None]
BackendFactory: TypeAlias = Callable[[Path], tuple[Recognizer, AudioStream, Cleanup]]


def model_candidates(explicit: str | Path | None = None) -> list[Path]:
    """Где искать модель: явный путь, env, кэш пользователя, exe/_MEIPASS, репозиторий, cwd."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    for env_name in ("LEDHUB_VOSK_MODEL", "LED_HUB_VOSK_MODEL"):
        value = os.environ.get(env_name)
        if value:
            candidates.append(Path(value).expanduser())
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / DEFAULT_MODEL_NAME)
    root = models_root()
    candidates.append(root / DEFAULT_MODEL_NAME)
    try:
        extra_models = sorted(
            path
            for path in root.iterdir()
            if path.is_dir() and path.name != DEFAULT_MODEL_NAME and is_model_installed(path)
        )
    except OSError:
        extra_models = []
    candidates.extend(extra_models)
    if getattr(sys, "frozen", False):
        bundled = getattr(sys, "_MEIPASS", None)
        if bundled:
            candidates.append(Path(bundled) / DEFAULT_MODEL_NAME)
    candidates.append(Path(__file__).resolve().parents[2] / DEFAULT_MODEL_NAME)
    candidates.append(Path.cwd() / DEFAULT_MODEL_NAME)

    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path.resolve()) if path.exists() else str(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def find_model_path(explicit: str | Path | None = None) -> Path | None:
    """Первый существующий каталог модели; явный путь не подменяется."""
    if explicit:
        path = Path(explicit).expanduser()
        return path if path.is_dir() else None
    for path in model_candidates():
        if path.is_dir():
            return path
    return None


def _open_backend(model_path: Path) -> tuple[Recognizer, AudioStream, Cleanup]:
    import pyaudio
    import vosk

    model = vosk.Model(str(model_path))
    recognizer = vosk.KaldiRecognizer(model, SAMPLE_RATE)
    audio = pyaudio.PyAudio()
    stream = audio.open(
        format=pyaudio.paInt16,
        channels=CHANNELS,
        rate=SAMPLE_RATE,
        input=True,
        frames_per_buffer=BUFFER_FRAMES,
    )

    def cleanup() -> None:
        for action in (stream.stop_stream, stream.close, audio.terminate):
            try:
                action()
            except Exception:
                pass

    return recognizer, stream, cleanup


class VoiceWorker(threading.Thread):
    """Поток распознавания: модель, микрофон, stable partial, dedupe."""

    def __init__(
        self,
        model_path: Path,
        on_text: TextCallback,
        on_status: StatusCallback,
        on_error: StatusCallback | None = None,
        *,
        gate: GateCallback | None = None,
        backend_factory: BackendFactory | None = None,
        clock: Callable[[], float] = time.monotonic,
        stable_partial_sec: float = STABLE_PARTIAL_SEC,
    ) -> None:
        super().__init__(name="ledhub-voice", daemon=True)
        self._model_path = Path(model_path)
        self._on_text = on_text
        self._on_status = on_status
        self._on_error = on_error or on_status
        self._gate = gate
        self._backend_factory = backend_factory or _open_backend
        self._clock = clock
        self._stable_partial_sec = stable_partial_sec
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._stream: AudioStream | None = None
        self._cleanup: Cleanup | None = None
        self._partial_executed = ""

    @property
    def stopping(self) -> bool:
        return self._stop_event.is_set()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            stream = self._stream
        if stream is not None:
            try:
                stream.stop_stream()
            except Exception:
                pass

    def run(self) -> None:
        self._emit_status("Загрузка модели…")
        try:
            recognizer, stream, cleanup = self._backend_factory(self._model_path)
            with self._lock:
                self._stream = stream
                self._cleanup = cleanup
            self._emit_status("Слушаю…")
            self._listen(recognizer, stream)
        except Exception as exc:  # noqa: BLE001 - audio deps raise anything
            if not self.stopping:
                self._emit_error(f"Ошибка микрофона: {exc}")
        finally:
            self._close()
            self._emit_status("Микрофон выключен")

    def _listen(self, recognizer: Recognizer, stream: AudioStream) -> None:
        pending = ""
        pending_since = 0.0
        executed = False
        while not self.stopping:
            try:
                data = stream.read(READ_FRAMES, exception_on_overflow=False)
            except Exception:
                if self.stopping:
                    break
                raise
            if not data:
                continue
            if recognizer.AcceptWaveform(data):
                text = self._json_field(recognizer.Result(), "text")
                pending = ""
                executed = False
                previous = self._partial_executed
                self._partial_executed = ""
                if text and text != previous and self._passes_gate(text, False):
                    self._emit_text(text, True)
            else:
                text = self._json_field(recognizer.PartialResult(), "partial")
                now = self._clock()
                if text != pending:
                    pending = text
                    pending_since = now
                    executed = False
                if (
                    text
                    and not executed
                    and now - pending_since >= self._stable_partial_sec
                    and self._passes_gate(text, True)
                ):
                    executed = True
                    self._partial_executed = text
                    self._emit_text(text, False)

    @staticmethod
    def _json_field(raw: str, key: str) -> str:
        try:
            value = json.loads(raw).get(key, "")
        except (TypeError, ValueError):
            return ""
        return " ".join(str(value).split())

    def _passes_gate(self, text: str, partial: bool) -> bool:
        if self._gate is None:
            return True
        try:
            return bool(self._gate(text, partial))
        except Exception:
            return False

    def _emit_text(self, text: str, is_final: bool) -> None:
        try:
            self._on_text(text, is_final)
        except Exception:
            pass

    def _emit_status(self, message: str) -> None:
        try:
            self._on_status(message)
        except Exception:
            pass

    def _emit_error(self, message: str) -> None:
        try:
            self._on_error(message)
        except Exception:
            pass

    def _close(self) -> None:
        with self._lock:
            cleanup = self._cleanup
            self._stream = None
            self._cleanup = None
        if cleanup is not None:
            try:
                cleanup()
            except Exception:
                pass