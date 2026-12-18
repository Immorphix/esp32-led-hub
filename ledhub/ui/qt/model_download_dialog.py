"""Диалог скачивания модели Vosk в фоновом потоке."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from ...voice import model_manager


class ModelDownloadWorker(QThread):
    """Скачивает модель в отдельном потоке и сообщает прогресс."""

    progress = Signal(int, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.result_path: Path | None = None
        self.error: str = ""

    def run(self) -> None:
        try:
            self.result_path = model_manager.download_model(progress=self._on_progress)
            self.error = ""
        except Exception as exc:  # noqa: BLE001 - сеть/архив могут выдать что угодно
            self.error = str(exc) or exc.__class__.__name__

    def _on_progress(self, done: int, total: int) -> None:
        if self.isInterruptionRequested():
            raise model_manager.ModelDownloadError("Скачивание отменено")
        self.progress.emit(done, total)


class ModelDownloadDialog(QDialog):
    """Модальное окно прогресса скачивания модели Vosk."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Голос: модель Vosk")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.result_path: Path | None = None
        self.error_message = ""
        self._worker: ModelDownloadWorker | None = None

        self.status_label = QLabel("Скачивание модели Vosk (~45 МБ)…")
        self.status_label.setWordWrap(True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.close_button = QPushButton("Отмена")
        self.close_button.clicked.connect(self._on_close_clicked)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status_label)
        layout.addWidget(self.progress_bar)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def _on_close_clicked(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            self.close_button.setEnabled(False)
            self.close_button.setText("Отмена…")
            return
        self.reject()

    def start(self) -> None:
        worker = ModelDownloadWorker(self)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(min(1000, int(done * 1000 / total)))
            self.status_label.setText(f"Скачано {done / 1048576:.1f} / {total / 1048576:.1f} МБ")
        else:
            self.progress_bar.setRange(0, 0)
            self.status_label.setText(f"Скачано {done / 1048576:.1f} МБ")

    def _on_finished(self) -> None:
        worker = self._worker
        if worker is None:
            return
        if worker.error:
            self.error_message = worker.error
            self.status_label.setText(f"Не удалось скачать модель: {worker.error}")
            self.close_button.setText("Закрыть")
            self.close_button.setEnabled(True)
            return
        self.result_path = worker.result_path
        self.close_button.setText("Закрыть")
        self.accept()

    def reject(self) -> None:  # noqa: N802 - Qt API
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            return
        super().reject()


def ask_model_action(parent=None) -> str:
    """Спрашивает пользователя: скачать модель, открыть страницу или отменить."""
    box = QMessageBox(parent)
    box.setWindowTitle("Голосовое управление")
    box.setText("Для голосового управления нужна модель Vosk (~45 МБ).")
    box.setInformativeText(
        "Скачать сейчас в папку пользователя или открыть страницу моделей Vosk?"
    )
    download_button = box.addButton("Скачать модель (~45 МБ)", QMessageBox.ButtonRole.AcceptRole)
    page_button = box.addButton("Открыть страницу моделей", QMessageBox.ButtonRole.ActionRole)
    cancel_button = box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked is download_button:
        return "download"
    if clicked is page_button:
        return "page"
    return "cancel"


def download_model_interactive(parent=None) -> Path | None:
    """Показывает диалог скачивания; возвращает путь к модели или None."""
    dialog = ModelDownloadDialog(parent)
    dialog.start()
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.result_path
    return None
