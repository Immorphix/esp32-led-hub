"""Offscreen-тесты диалога скачивания модели Vosk и интеграции с MainWindow.

Реальная сеть и модальные циклы не используются: model_manager.download_model,
ModelDownloadDialog, ask_model_action/QMessageBox и voice.start подменяются.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox as RealMessageBox

from ledhub.ui.qt import devices_tab as devices_tab_module
from ledhub.ui.qt import main_window as main_window_module
from ledhub.ui.qt import model_download_dialog as dialog_module
from ledhub.ui.qt import voice_service as voice_service_module
from ledhub.ui.qt.main_window import MainWindow
from ledhub.ui.qt.model_download_dialog import (
    ModelDownloadDialog,
    ModelDownloadWorker,
    ask_model_action,
    download_model_interactive,
)
from ledhub.ui.qt.voice_service import VoiceService
from ledhub.voice import model_manager
from ledhub.voice.model_manager import ModelDownloadError


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


# ---------- вспомогательные объекты ----------


class FakeWorker:
    """Подставной объект воркера для вызова _on_finished/_on_close_clicked."""

    def __init__(
        self,
        *,
        error: str = "",
        result_path: Path | None = None,
        running: bool = False,
    ) -> None:
        self.error = error
        self.result_path = result_path
        self._running = running
        self.interruptions = 0

    def isRunning(self) -> bool:  # noqa: N802 - Qt API
        return self._running

    def requestInterruption(self) -> None:  # noqa: N802 - Qt API
        self.interruptions += 1
        self._running = False


class FakeMessageBox:
    """Подставной QMessageBox: без exec-цикла, с выбором кнопки по индексу."""

    ButtonRole = RealMessageBox.ButtonRole
    instances: list["FakeMessageBox"] = []
    next_index = 0

    def __init__(self, parent=None) -> None:
        self.parent = parent
        self.title = ""
        self.text = ""
        self.informative = ""
        self.buttons: list[tuple[str, object]] = []
        self.executed = False
        FakeMessageBox.instances.append(self)

    def setWindowTitle(self, title: str) -> None:  # noqa: N802
        self.title = title

    def setText(self, text: str) -> None:  # noqa: N802
        self.text = text

    def setInformativeText(self, text: str) -> None:  # noqa: N802
        self.informative = text

    def addButton(self, text: str, role) -> int:  # noqa: N802
        self.buttons.append((text, role))
        return len(self.buttons) - 1

    def exec(self) -> int:  # noqa: N802
        self.executed = True
        return 0

    def clickedButton(self):  # noqa: N802
        return self._clicked_index

    @property
    def _clicked_index(self) -> int:
        return FakeMessageBox.next_index


def make_fake_dialog_class(code: int, result_path: Path | None = None):
    instances: list[object] = []

    class FakeDialog:
        def __init__(self, parent=None) -> None:
            self.parent = parent
            self.started = False
            self.result_path = result_path
            instances.append(self)

        def start(self) -> None:
            self.started = True

        def exec(self) -> int:  # noqa: N802
            return code

    FakeDialog.instances = instances
    return FakeDialog


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(devices_tab_module, "list_ports", lambda: [])
    win = MainWindow(config_path=tmp_path / "cfg.json", start_link=False)
    yield win
    win.animations.cancel()
    win.scenarios._dirty = False
    win._force_quit = True
    win.voice.stop()
    win.link.stop()
    win._night_timer.stop()
    win._status_timer.stop()
    win.close()
    win.deleteLater()
    qapp.processEvents()


def _log_text(window: MainWindow) -> str:
    return window.control.log_view.toPlainText()


# ---------- 1-3. ModelDownloadWorker ----------


def test_worker_run_success_reports_progress_and_result(tmp_path, monkeypatch, qapp):
    model_path = tmp_path / "vosk-model-small-ru-0.22"
    model_path.mkdir()
    seen: list[tuple[int, int]] = []

    def fake_download_model(*, progress=None, **_kwargs):
        assert progress is not None
        progress(100, 200)
        progress(200, 200)
        return model_path

    monkeypatch.setattr(model_manager, "download_model", fake_download_model)
    worker = ModelDownloadWorker()
    emitted: list[tuple[int, int]] = []
    worker.progress.connect(lambda done, total: emitted.append((done, total)))

    worker.run()

    assert worker.result_path == model_path
    assert worker.error == ""
    assert emitted == [(100, 200), (200, 200)]


def test_worker_run_records_download_error(monkeypatch, qapp):
    def failing_download_model(*, progress=None, **_kwargs):
        raise ModelDownloadError("сеть недоступна")

    monkeypatch.setattr(model_manager, "download_model", failing_download_model)
    worker = ModelDownloadWorker()

    worker.run()

    assert worker.result_path is None
    assert "сеть недоступна" in worker.error


def test_worker_run_cancel_via_interruption_raises_cancelled(monkeypatch, qapp):
    import threading

    entered = threading.Event()
    release = threading.Event()
    progress_called: list[tuple[int, int]] = []

    def fake_download_model(*, progress=None, **_kwargs):
        assert progress is not None
        entered.set()
        assert release.wait(3.0)
        progress(50, 100)
        progress_called.append((50, 100))
        return Path("never")

    monkeypatch.setattr(model_manager, "download_model", fake_download_model)
    worker = ModelDownloadWorker()
    worker.start()
    try:
        # requestInterruption() в Qt работает только у запущенного потока.
        assert entered.wait(3.0)
        worker.requestInterruption()
        assert worker.isInterruptionRequested() is True
        release.set()
        assert worker.wait(5000) is True
    finally:
        release.set()
        worker.wait(5000)

    assert worker.result_path is None
    assert "отменено" in worker.error.lower()
    assert progress_called == []


# ---------- 4. ModelDownloadDialog ----------


def test_dialog_initial_state_and_progress_handling(qapp):
    dialog = ModelDownloadDialog()

    assert dialog.windowTitle() == "Голос: модель Vosk"
    assert dialog.isModal() is True
    assert dialog.result_path is None
    assert dialog.error_message == ""
    assert dialog.close_button.text() == "Отмена"
    assert dialog.progress_bar.minimum() == 0
    assert dialog.progress_bar.maximum() == 1000
    assert dialog.progress_bar.value() == 0
    assert "Скачивание модели Vosk" in dialog.status_label.text()

    dialog._on_progress(1024 * 1024, 2 * 1024 * 1024)
    assert dialog.progress_bar.minimum() == 0
    assert dialog.progress_bar.maximum() == 1000
    assert dialog.progress_bar.value() == 500
    assert dialog.status_label.text() == "Скачано 1.0 / 2.0 МБ"
    assert "МБ" in dialog.status_label.text()

    # done больше total не выходит за 1000.
    dialog._on_progress(3 * 1024 * 1024, 2 * 1024 * 1024)
    assert dialog.progress_bar.value() == 1000

    # total == 0: неопределённый прогресс (0..0) и подпись без "/".
    dialog._on_progress(1024 * 1024, 0)
    assert dialog.progress_bar.minimum() == 0
    assert dialog.progress_bar.maximum() == 0
    assert dialog.status_label.text() == "Скачано 1.0 МБ"
    assert "МБ" in dialog.status_label.text()


def test_dialog_finished_with_error_shows_message_and_enables_close(qapp):
    dialog = ModelDownloadDialog()
    dialog._worker = FakeWorker(error="boom")

    dialog._on_finished()

    assert dialog.error_message == "boom"
    assert dialog.result_path is None
    assert "Не удалось скачать модель: boom" in dialog.status_label.text()
    assert dialog.close_button.text() == "Закрыть"
    assert dialog.close_button.isEnabled() is True
    assert dialog.result() != QDialog.DialogCode.Accepted


def test_dialog_finished_with_success_sets_result_path(qapp, tmp_path):
    dialog = ModelDownloadDialog()
    model_path = tmp_path / "vosk-model-small-ru-0.22"
    dialog._worker = FakeWorker(result_path=model_path)

    dialog._on_finished()

    assert dialog.error_message == ""
    assert dialog.result_path == model_path
    assert dialog.close_button.text() == "Закрыть"
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_dialog_close_requests_interruption_while_running(qapp):
    dialog = ModelDownloadDialog()
    rejected: list[bool] = []
    dialog.rejected.connect(lambda: rejected.append(True))
    running = FakeWorker(running=True)
    dialog._worker = running

    dialog._on_close_clicked()

    assert running.interruptions == 1
    assert dialog.close_button.isEnabled() is False
    assert dialog.close_button.text() == "Отмена…"
    assert rejected == []

    finished = FakeWorker(running=False)
    dialog._worker = finished
    dialog.close_button.setEnabled(True)
    dialog.close_button.setText("Отмена")
    dialog._on_close_clicked()

    assert finished.interruptions == 0
    assert rejected == [True]
    assert dialog.result() == QDialog.DialogCode.Rejected


# ---------- 5. ask_model_action ----------


@pytest.mark.parametrize(
    ("clicked_index", "expected"),
    [(0, "download"), (1, "page"), (2, "cancel")],
)
def test_ask_model_action_returns_selected_button(qapp, monkeypatch, clicked_index, expected):
    FakeMessageBox.instances = []
    FakeMessageBox.next_index = clicked_index
    monkeypatch.setattr(dialog_module, "QMessageBox", FakeMessageBox)

    result = ask_model_action()

    assert result == expected
    assert len(FakeMessageBox.instances) == 1
    box = FakeMessageBox.instances[0]
    assert box.title == "Голосовое управление"
    assert "Vosk" in box.text
    assert "Скачать сейчас" in box.informative
    assert box.executed is True
    assert [text for text, _role in box.buttons] == [
        "Скачать модель (~45 МБ)",
        "Открыть страницу моделей",
        "Отмена",
    ]
    assert [role for _text, role in box.buttons] == [
        RealMessageBox.ButtonRole.AcceptRole,
        RealMessageBox.ButtonRole.ActionRole,
        RealMessageBox.ButtonRole.RejectRole,
    ]


# ---------- 6. download_model_interactive ----------


def test_download_model_interactive_accepted_returns_path(qapp, monkeypatch, tmp_path):
    model_path = tmp_path / "vosk-model-small-ru-0.22"
    fake_cls = make_fake_dialog_class(QDialog.DialogCode.Accepted, model_path)
    monkeypatch.setattr(dialog_module, "ModelDownloadDialog", fake_cls)

    result = download_model_interactive()

    assert result == model_path
    assert len(fake_cls.instances) == 1
    assert fake_cls.instances[0].started is True


def test_download_model_interactive_rejected_returns_none(qapp, monkeypatch):
    fake_cls = make_fake_dialog_class(QDialog.DialogCode.Rejected)
    monkeypatch.setattr(dialog_module, "ModelDownloadDialog", fake_cls)

    result = download_model_interactive()

    assert result is None
    assert len(fake_cls.instances) == 1
    assert fake_cls.instances[0].started is True


# ---------- 7. MainWindow._toggle_mic ----------


class FakeDesktopServices:
    urls: list[QUrl] = []

    @staticmethod
    def openUrl(url):  # noqa: N802
        FakeDesktopServices.urls.append(url)
        return True


def test_toggle_mic_no_model_page_opens_official_page(window, monkeypatch):
    FakeDesktopServices.urls = []
    ask_calls: list[object] = []
    start_calls: list[bool] = []
    monkeypatch.setattr(main_window_module.recognition, "find_model_path", lambda *_args: None)
    monkeypatch.setattr(main_window_module, "QDesktopServices", FakeDesktopServices)
    monkeypatch.setattr(
        main_window_module,
        "ask_model_action",
        lambda parent=None: ask_calls.append(parent) or "page",
    )
    monkeypatch.setattr(window.voice, "start", lambda: start_calls.append(True) or True)
    before = window.control.voice_status.text()

    window._toggle_mic()

    assert ask_calls == [window]
    assert [url.toString() for url in FakeDesktopServices.urls] == [
        model_manager.OFFICIAL_MODELS_PAGE
    ]
    assert start_calls == []
    assert window.control.voice_status.text() == before


def test_toggle_mic_no_model_cancel_does_nothing(window, monkeypatch):
    FakeDesktopServices.urls = []
    ask_calls: list[object] = []
    start_calls: list[bool] = []
    monkeypatch.setattr(main_window_module.recognition, "find_model_path", lambda *_args: None)
    monkeypatch.setattr(main_window_module, "QDesktopServices", FakeDesktopServices)
    monkeypatch.setattr(
        main_window_module,
        "ask_model_action",
        lambda parent=None: ask_calls.append(parent) or "cancel",
    )
    monkeypatch.setattr(window.voice, "start", lambda: start_calls.append(True) or True)
    before = window.control.voice_status.text()
    log_before = _log_text(window)

    window._toggle_mic()

    assert ask_calls == [window]
    assert FakeDesktopServices.urls == []
    assert start_calls == []
    assert window.control.voice_status.text() == before
    assert _log_text(window) == log_before
    assert window.control.mic_button.text() != "🛑 Выключить микрофон"


def test_toggle_mic_download_success_starts_voice_and_logs(window, monkeypatch, tmp_path):
    model_path = tmp_path / "vosk-model-small-ru-0.22"
    model_path.mkdir()
    start_calls: list[bool] = []
    download_calls: list[object] = []
    monkeypatch.setattr(main_window_module.recognition, "find_model_path", lambda *_args: None)
    monkeypatch.setattr(
        main_window_module,
        "ask_model_action",
        lambda parent=None: "download",
    )
    monkeypatch.setattr(
        main_window_module,
        "download_model_interactive",
        lambda parent=None: download_calls.append(parent) or model_path,
    )
    monkeypatch.setattr(window.voice, "start", lambda: start_calls.append(True) or True)

    window._toggle_mic()

    assert download_calls == [window]
    assert start_calls == [True]
    assert "Выключить микрофон" in window.control.mic_button.text()
    assert "Загрузка модели" in window.control.voice_status.text()
    log = _log_text(window)
    assert "Модель Vosk готова" in log
    assert str(model_path) in log


def test_toggle_mic_download_cancelled_logs_and_does_not_start_voice(window, monkeypatch):
    start_calls: list[bool] = []
    monkeypatch.setattr(main_window_module.recognition, "find_model_path", lambda *_args: None)
    monkeypatch.setattr(
        main_window_module,
        "ask_model_action",
        lambda parent=None: "download",
    )
    monkeypatch.setattr(
        main_window_module,
        "download_model_interactive",
        lambda parent=None: None,
    )
    monkeypatch.setattr(window.voice, "start", lambda: start_calls.append(True) or True)

    window._toggle_mic()

    assert start_calls == []
    assert window.control.voice_status.text() == "Модель Vosk не скачана"
    assert "color" in window.control.voice_status.styleSheet()
    assert "не скачана" in _log_text(window)
    assert "Выключить микрофон" not in window.control.mic_button.text()


def test_toggle_mic_existing_model_starts_without_asking(window, monkeypatch, tmp_path):
    model_path = tmp_path / "vosk-model-small-ru-0.22"
    model_path.mkdir()
    start_calls: list[bool] = []

    def forbidden_ask(*_args, **_kwargs):
        raise AssertionError("ask_model_action не должен вызываться при наличии модели")

    monkeypatch.setattr(
        main_window_module.recognition,
        "find_model_path",
        lambda *_args: model_path,
    )
    monkeypatch.setattr(main_window_module, "ask_model_action", forbidden_ask)
    monkeypatch.setattr(window.voice, "start", lambda: start_calls.append(True) or True)

    window._toggle_mic()

    assert start_calls == [True]
    assert "Выключить микрофон" in window.control.mic_button.text()
    assert "Загрузка модели" in window.control.voice_status.text()


# ---------- 8. VoiceService.start без модели ----------


def test_voice_service_start_without_model_emits_error(qapp, monkeypatch, tmp_path):
    models = tmp_path / "models"
    monkeypatch.setenv("LEDHUB_MODELS_DIR", str(models))
    monkeypatch.setattr(voice_service_module.recognition, "find_model_path", lambda *_args: None)
    service = VoiceService(gate=lambda _text, _final: False)
    errors: list[str] = []
    service.error.connect(errors.append)
    statuses: list[str] = []
    service.status.connect(statuses.append)

    started = service.start()

    assert started is False
    assert len(errors) == 1
    message = errors[0]
    assert "Модель Vosk не найдена" in message
    assert "https://alphacephei.com/vosk/models" in message
    assert str(model_manager.model_dir()) in message
    assert "LEDHUB_VOSK_MODEL" in message
    assert statuses == []
    assert service._worker is None
    assert service.running is False


def test_voice_service_stop_keeps_alive_worker_and_blocks_duplicate_start(qapp, monkeypatch, tmp_path):
    started = []
    created = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.alive = True
            self.started = False
            self.stopped = False
            created.append(self)

        def start(self):
            self.started = True
            started.append(self)

        def stop(self):
            self.stopped = True

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return self.alive

    monkeypatch.setattr(voice_service_module.recognition, "find_model_path", lambda *_args: tmp_path)
    monkeypatch.setattr(voice_service_module.recognition, "VoiceWorker", FakeWorker)
    service = VoiceService(gate=lambda _text, _final: False)

    assert service.start() is True
    first = created[0]
    assert first.started

    service.stop(wait_sec=0.01)

    assert first.stopped is True
    assert service._worker is first
    assert service.running is True
    assert service.start() is True
    assert created == [first]
    assert started == [first]

    first.alive = False
    assert service.running is False
