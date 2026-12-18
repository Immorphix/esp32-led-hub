"""Главное окно Qt: три вкладки, serial-мост, ночной таймер."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
    QTabWidget,
)

from ... import config
from ...app import LedHubApp
from ...hardware.link import LinkState, SerialLink
from ...hardware.protocol import BoardEvent
from ...voice import model_manager, nlu, recognition
from .animation_controller import AnimationController
from .bridge import LinkBridge
from .control_tab import ControlTab
from .devices_tab import DevicesTab
from .model_download_dialog import ask_model_action, download_model_interactive
from .scenarios_tab import ScenariosTab
from .voice_service import VoiceService


class MainWindow(QMainWindow):
    def __init__(
        self,
        config_path: str | Path = config.CONFIG_FILE,
        start_link: bool = True,
    ) -> None:
        super().__init__()
        self.setWindowTitle("ESP32-S3 LED Hub")
        self.resize(820, 700)
        self._force_quit = False
        self.tray: QSystemTrayIcon | None = None
        self._config_path = Path(config_path)
        cfg = config.load(self._config_path)

        self.bridge = LinkBridge(self)
        self.link = SerialLink(
            self.bridge.on_event,
            self.bridge.on_state,
            forced_port=cfg.port,
            last_port=cfg.port,
            last_baud=cfg.baud,
            logger=self.bridge.on_log,
        )
        self.app = LedHubApp(self.link, cfg)
        self._night_active = False
        self._last_voice_ts = 0.0
        self.animations = AnimationController(self.app, self)
        self.voice = VoiceService(
            lambda text, partial: nlu.looks_like_voice_command(
                text, self.app.config.strip_names, partial=partial
            ),
            parent=self,
        )

        self._build()
        self._build_tray()
        self._connect()
        if start_link:
            self.link.start()

        self._night_timer = QTimer(self)
        self._night_timer.setInterval(30_000)
        self._night_timer.timeout.connect(self._check_night)
        self._night_timer.start()
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(5000)
        self._status_timer.timeout.connect(self._poll_status)
        self._status_timer.start()
        self.statusBar().showMessage("Поиск платы…")

    # ---------- построение ----------

    def _build(self) -> None:
        tabs = QTabWidget()
        self.control = ControlTab(self.app, self.link, self._save_config, self._append_log)
        self.scenarios = ScenariosTab(self.app, self._save_config, self._append_log)
        self.devices = DevicesTab(self.app, self.link, self._save_config, self._append_log)
        tabs.addTab(self.control, "Управление")
        tabs.addTab(self.scenarios, "Сценарии")
        tabs.addTab(self.devices, "Устройства")
        self.setCentralWidget(tabs)
        self.control.log_view.document().setMaximumBlockCount(500)

    def _connect(self) -> None:
        self.bridge.board_event.connect(self._on_board_event)
        self.bridge.link_state.connect(self._on_link_state)
        self.bridge.log_message.connect(self._append_log)
        self.devices.names_changed.connect(self.control.refresh_names)
        self.devices.target_changed.connect(self.control.refresh_slots)
        self.control.mic_toggle_requested.connect(self._toggle_mic)
        self.control.fade_requested.connect(self._start_fade)
        self.control.cycle_requested.connect(self._start_cycle)
        self.control.animation_stop_requested.connect(self._stop_animation)
        self.control.manual_command.connect(self._cancel_animation)
        self.scenarios.test_motion_requested.connect(self._start_motion)
        self.scenarios.scenario_run_requested.connect(self._start_scenario)
        self.scenarios.scenario_stop_requested.connect(self._stop_animation)
        self.animations.progress.connect(self.scenarios.update_progress)
        self.voice.text.connect(self._on_voice_text)
        self.voice.status.connect(self._on_voice_status)
        self.voice.error.connect(self._on_voice_error)
        self.animations.changed.connect(self._append_log)
        self.animations.finished.connect(self._on_animation_finished)

    # ---------- события ----------

    def _on_board_event(self, event: BoardEvent) -> None:
        self.app.handle_event(event)
        if event.kind == "button_on":
            self._cancel_animation()
            self.control.sync_from_app()
            self._append_log("Кнопка платы: подсветка ВКЛ")
        elif event.kind == "button_off":
            self._cancel_animation()
            self.control.sync_from_app()
            self._append_log("Кнопка платы: подсветка ВЫКЛ")
        elif event.kind == "found":
            self.devices.add_found(event.mac, event.rssi or 0, event.name)
        elif event.kind == "raw":
            if event.text.lstrip().startswith('{"type":"status"'):
                self._handle_status_json(event.text)
            else:
                self._append_log(event.text)

    def _on_link_state(self, state: LinkState) -> None:
        self.control.set_link_state(state)
        if state.connected:
            self.statusBar().showMessage(f"Подключено: {state.port} @ {state.baud}")
            self.devices.refresh_devices()
            QTimer.singleShot(3000, self.devices.refresh_devices)
            QTimer.singleShot(8000, self.devices.refresh_devices)
        else:
            self.statusBar().showMessage(state.message or "Нет связи")

    def _toggle_mic(self) -> None:
        if self.voice.running:
            self.voice.stop()
            self.control.set_voice_running(False)
            self.control.set_voice_status("Микрофон выключен")
            return
        if recognition.find_model_path() is None:
            action = ask_model_action(self)
            if action == "page":
                QDesktopServices.openUrl(QUrl(model_manager.OFFICIAL_MODELS_PAGE))
                return
            if action != "download":
                return
            self.control.set_voice_status("Скачивание модели Vosk…")
            path = download_model_interactive(self)
            if path is None:
                self.control.set_voice_status("Модель Vosk не скачана", error=True)
                self._append_log("🎤 Модель Vosk не скачана; голос недоступен")
                return
            self._append_log(f"🎤 Модель Vosk готова: {path}")
        self.control.set_voice_status("Загрузка модели…")
        started = self.voice.start()
        self.control.set_voice_running(started)

    def _on_voice_status(self, message: str) -> None:
        self.control.set_voice_status(message)
        if message == "Микрофон выключен":
            self.control.set_voice_running(False)
        self._append_log(f"🎤 {message}")

    def _on_voice_error(self, message: str) -> None:
        self.control.set_voice_status(message, error=True)
        self.control.set_voice_running(False)
        self._append_log(f"🎤 {message}")

    def _on_voice_text(self, text: str, is_final: bool) -> None:
        now = time.monotonic()
        if now - self._last_voice_ts < 2.0:
            self._append_log(f"🎤 пропуск: {text}")
            return
        command = nlu.parse_command(text, self.app.config.strip_names)
        if command.is_empty:
            return
        self._last_voice_ts = now
        self.control.set_voice_last(text)
        self._append_log(f"🎤 {'команда' if is_final else 'частичная'}: {text}")
        self._cancel_animation()
        self.app.apply_voice(command, animation_handler=self.animations.start_action)
        self.control.sync_from_app()

    def _start_fade(self, target: int) -> None:
        self.scenarios.set_scenario_running(False)
        self.animations.start_fade(target, None, 10)
        self.control.sync_from_app()

    def _start_cycle(self, target: int) -> None:
        self.scenarios.set_scenario_running(False)
        self.animations.start_cycle(target)
        self.control.sync_from_app()

    def _start_motion(self) -> None:
        self.scenarios.set_scenario_running(False)
        if not self.animations.start_motion():
            self._append_log(self.animations.last_error or "Сценарий движения выключен")
            return
        self.control.sync_from_app()

    def _cancel_animation(self) -> None:
        self.animations.cancel()
        self.scenarios.set_scenario_running(False)

    def _stop_animation(self) -> None:
        self._cancel_animation()

    def _start_scenario(self, scenario, dry_run: bool = False) -> None:
        if not self.animations.start_scenario(scenario, dry_run=dry_run):
            message = self.animations.last_error or "Не удалось запустить сценарий"
            self._append_log(message)
            self.scenarios.set_error(message)
            return
        self.scenarios.set_scenario_running(True)

    def _on_animation_finished(self, _kind: str) -> None:
        if _kind == "scenario":
            self.scenarios.set_scenario_running(False)
        self.control.sync_from_app()
        self._append_log("Анимация завершена")

    def _handle_status_json(self, text: str) -> None:
        try:
            data = json.loads(text)
        except ValueError:
            return
        if not isinstance(data, dict) or data.get("type") != "status":
            return
        self.devices.update_status(data)
        self.control.refresh_slots()
        self.scenarios.refresh_slots()

    def _poll_status(self) -> None:
        if self.link.connected:
            self.link.send("status json")

    def _append_log(self, text: str) -> None:
        control = getattr(self, "control", None)
        if control is None:
            return
        if text:
            control.log_view.append(text)

    # ---------- служебное ----------

    def _save_config(self) -> None:
        config.save(self.app.snapshot(), self._config_path)

    def _check_night(self) -> None:
        action = self.app.night_action(datetime.now().strftime("%H:%M"))
        if action is None:
            self._night_active = False
            return
        if self._night_active or self.animations.active:
            return
        self.app.apply_night(action)
        self.control.sync_from_app()
        self._night_active = True
        self._append_log("Ночной режим включён")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.tray is not None and not self._force_quit:
            event.ignore()
            self.hide()
            self.tray.showMessage(
                "ESP32-S3 LED Hub",
                "Свернуто в трей",
                QSystemTrayIcon.MessageIcon.Information,
                2000,
            )
            return
        if self.scenarios.has_unsaved_changes():
            answer = QMessageBox.question(
                self,
                "Несохранённые изменения",
                "Есть несохранённые изменения сценария. Выйти без сохранения?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.animations.cancel()
        self.voice.stop()
        self._save_config()
        self.link.stop()
        super().closeEvent(event)

    # ---------- системный трей ----------

    def _build_tray(self) -> None:
        if QApplication.platformName() == "offscreen":
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self._tray_icon(), self)
        tray.setToolTip("ESP32-S3 LED Hub")
        menu = QMenu(self)
        menu.addAction("Открыть", self._restore_from_tray)
        menu.addSeparator()
        menu.addAction("Выход", self._quit_from_tray)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self.tray = tray

    def _tray_icon(self) -> QIcon:
        pixmap = QPixmap(64, 64)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffbe6e"))
        painter.drawEllipse(8, 8, 48, 48)
        painter.setBrush(QColor("#1e1e1e"))
        painter.drawEllipse(22, 22, 20, 20)
        painter.end()
        return QIcon(pixmap)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        self._force_quit = True
        self.close()
        QApplication.quit()
