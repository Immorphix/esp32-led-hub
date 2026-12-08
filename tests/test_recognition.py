"""Тесты распознавания без микрофона: подменяем backend и часы."""

from pathlib import Path

from ledhub.voice import recognition


class Clock:
    def __init__(self, step: float = 0.2) -> None:
        self.value = 0.0
        self.step = step

    def __call__(self) -> float:
        current = self.value
        self.value += self.step
        return current


class FakeStream:
    def __init__(self) -> None:
        self.stopped = False

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        return b"\x00\x00"

    def stop_stream(self) -> None:
        self.stopped = True


class FakeRecognizer:
    def __init__(self, final: str | None = None, partial: str = "") -> None:
        self.final = final
        self.partial = partial

    def AcceptWaveform(self, data: bytes) -> bool:
        return self.final is not None

    def Result(self) -> str:
        return '{"text": "%s"}' % self.final

    def PartialResult(self) -> str:
        return '{"partial": "%s"}' % self.partial


def test_find_model_path_explicit(tmp_path):
    model = tmp_path / recognition.DEFAULT_MODEL_NAME
    model.mkdir()
    assert recognition.find_model_path(model) == model
    assert recognition.find_model_path(tmp_path / "missing") is None


def test_find_model_path_env(tmp_path, monkeypatch):
    model = tmp_path / "model"
    model.mkdir()
    monkeypatch.setenv("LEDHUB_VOSK_MODEL", str(model))
    assert recognition.find_model_path() == model


def test_final_text_emits_status_and_cleanup():
    events: list[object] = []
    statuses: list[str] = []
    holder: dict[str, object] = {}

    def gate(text: str, partial: bool) -> bool:
        assert partial is False
        holder["worker"].stop()
        return True

    def cleanup() -> None:
        events.append("cleanup")

    worker = recognition.VoiceWorker(
        Path("model"),
        lambda text, is_final: events.append((text, is_final)),
        statuses.append,
        gate=gate,
        backend_factory=lambda _path: (
            FakeRecognizer(final="включи свет"),
            FakeStream(),
            cleanup,
        ),
        clock=Clock(),
    )
    holder["worker"] = worker
    worker.start()
    worker.join(2.0)
    assert not worker.is_alive()
    assert events == [("включи свет", True), "cleanup"]
    assert statuses[0] == "Загрузка модели…"
    assert "Слушаю…" in statuses
    assert statuses[-1] == "Микрофон выключен"


def test_stable_partial_emitted_once():
    texts: list[tuple[str, bool]] = []
    calls: list[tuple[str, bool]] = []
    holder: dict[str, object] = {}

    def gate(text: str, partial: bool) -> bool:
        calls.append((text, partial))
        holder["worker"].stop()
        return True

    worker = recognition.VoiceWorker(
        Path("model"),
        lambda text, is_final: texts.append((text, is_final)),
        lambda _message: None,
        gate=gate,
        backend_factory=lambda _path: (
            FakeRecognizer(partial="включи"),
            FakeStream(),
            lambda: None,
        ),
        clock=Clock(0.2),
    )
    holder["worker"] = worker
    worker.start()
    worker.join(2.0)
    assert calls == [("включи", True)]
    assert texts == [("включи", False)]


def test_backend_error_reports_and_stops():
    errors: list[str] = []
    statuses: list[str] = []

    def backend(_path):
        raise RuntimeError("нет модели")

    worker = recognition.VoiceWorker(
        Path("model"),
        lambda _text, _final: None,
        statuses.append,
        errors.append,
        backend_factory=backend,
    )
    worker.start()
    worker.join(2.0)
    assert errors and "нет модели" in errors[-1]
    assert statuses[-1] == "Микрофон выключен"