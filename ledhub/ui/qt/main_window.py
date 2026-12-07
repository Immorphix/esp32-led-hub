"""Главное окно Qt: три вкладки, serial-мост, ночной таймер."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMainWindow, QTabWidget

from ... import config
from ...app import LedHubApp
from ...hardware.link import LinkState, SerialLink
from ...hardware.protocol import BoardEvent
from .bridge import LinkBridge
from .control_tab import ControlTab
from .devices_tab import DevicesTab
from .scenarios_tab import ScenariosTab


class MainWindow(QMainWindow):
    def __init__(
        self,
        config_path: str | Path = config.CONFIG_FILE,
        start_link: bool = True,
    ) -> None:
        super().__init__()
        self.setWindowTitle("ESP32-S3 LED Hub")
        self.resize(820, 700)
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
        self.app = LedHubApp(self.link, cfg, log=self._append_log)
        self._night_active = False

        self._build()
        self._connect()
        if start_link:
            self.link.start()

        self._night_timer = QTimer(self)
        self._night_timer.setInterval(30_000)
        self._night_timer.timeout.connect(self._check_night)
        self._night_timer.start()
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

    # ---------- события ----------

    def _on_board_event(self, event: BoardEvent) -> None:
        self.app.handle_event(event)
        if event.kind == "status":
            self.control.set_strip_status(self.app.online.strip1, self.app.online.strip2)
        elif event.kind == "button_on":
            self.control.sync_from_app()
            self._append_log("Кнопка платы: подсветка ВКЛ")
        elif event.kind == "button_off":
            self.control.sync_from_app()
            self._append_log("Кнопка платы: подсветка ВЫКЛ")
        elif event.kind == "raw":
            self._append_log(event.text)

    def _on_link_state(self, state: LinkState) -> None:
        self.control.set_link_state(state)
        if state.connected:
            self.statusBar().showMessage(f"Подключено: {state.port} @ {state.baud}")
        else:
            self.statusBar().showMessage(state.message or "Нет связи")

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
        if self._night_active:
            return
        self.app.apply_night(action)
        self.control.sync_from_app()
        self._night_active = True
        self._append_log("Ночной режим включён")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._save_config()
        self.link.stop()
        super().closeEvent(event)
