import os
import sys
import time
from datetime import datetime

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QScrollArea,
    QListWidget,
    QColorDialog,
)

import serial

STRIPS = [
    {
        "id": 1,
        "name": "Лента 1",
        "gui_target": 1,
        "power": True,
        "r": 255,
        "g": 190,
        "b": 110,
        "bright": 100,
    },
    {
        "id": 2,
        "name": "Лента 2",
        "gui_target": 2,
        "power": True,
        "r": 0,
        "g": 0,
        "b": 255,
        "bright": 100,
    },
]

SCENES = []

SERIAL = {
    "port": os.environ.get("LED_HUB_PORT", "COM7"),
    "baud": int(os.environ.get("LED_HUB_BAUD", 921600)),
    "ser": None,
}


def clone_strips():
    return [dict(s) for s in STRIPS]


def new_strip():
    return {
        "id": max((int(s.get("id") or 0) for s in STRIPS), default=0) + 1,
        "name": f"Лента {len(STRIPS) + 1}",
        "gui_target": len(STRIPS) + 1,
        "power": True,
        "r": 255,
        "g": 190,
        "b": 110,
        "bright": 100,
    }


def serial_send(cmd: str) -> bool:
    try:
        if SERIAL["ser"] is None:
            SERIAL["ser"] = serial.Serial(SERIAL["port"], SERIAL["baud"], timeout=1)
        SERIAL["ser"].write((cmd + "\n").encode())
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[serial] {cmd} -> {exc}")
        return False


def send_strip(strip: dict, action: str) -> bool:
    t = strip.get("gui_target")
    if not t or int(t) > 2:
        return False
    t = int(t)
    if action == "power":
        cmd = f"{t} {'on' if strip.get('power') else 'off'}"
    elif action == "color":
        cmd = f"{t} rgb {int(strip.get('r') or 0)} {int(strip.get('g') or 0)} {int(strip.get('b') or 0)}"
    elif action == "brightness":
        cmd = f"{t} bri {int(strip.get('bright') or 0)}"
    else:
        return False
    return serial_send(cmd)


class StripCard(QWidget):
    def __init__(self, strip: dict, parent=None):
        super().__init__(parent)
        self.strip = dict(strip)
        self.setObjectName("stripCard")
        self.setStyleSheet(
            """
            QGroupBox {
                background: rgba(255, 255, 255, 0.06);
                border: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 24px;
            }
            """
        )
        self.setStyleSheet(
            """
            QWidget#stripCard {
                background: rgba(255, 255, 255, 0.06);
                border: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 24px;
            }
            """
        )
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(18, 18, 18, 18)
        self._layout.setSpacing(12)

        self.topRow = QHBoxLayout()
        self.nameEdit = QLineEdit(self.strip.get("name") or "")
        self.nameEdit.setPlaceholderText("Название")
        self.nameEdit.setFixedWidth(180)
        self.powerBtn = QPushButton("Светить" if self.strip.get("power") else "Выключить", self)
        self.removeBtn = QPushButton("×", self)
        self.topRow.addWidget(self.nameEdit)
        self.topRow.addWidget(self.powerBtn)
        self.topRow.addWidget(self.removeBtn)
        self._layout.addLayout(self.topRow)

        self.colorRow = QHBoxLayout()
        self.colorBtn = QPushButton("Цвет…", self)
        self.swatch = QLabel(self)
        self.swatch.setFixedSize(44, 44)
        self.swatch.setStyleSheet("background: transparent; border: none;")
        self.rgbLabel = QLabel(self)
        self.colorRow.addWidget(self.colorBtn)
        self.colorRow.addWidget(self.swatch)
        self.colorRow.addWidget(self.rgbLabel)
        self._layout.addLayout(self.colorRow)

        self.brightRow = QHBoxLayout()
        self.brightSlider = QSlider(self)
        self.brightSlider.setRange(0, 100)
        self.brightSlider.setValue(int(self.strip.get("bright") or 0))
        self.brightSlider.setOrientation(Qt.Horizontal)
        self.brightValue = QLabel(self)
        self.brightRow.addWidget(self.brightSlider)
        self.brightRow.addWidget(self.brightValue)
        self._layout.addLayout(self.brightRow)

        self.powerBtn.clicked.connect(self._on_power)
        self.colorBtn.clicked.connect(self._on_color)
        self.brightSlider.valueChanged.connect(self._on_brightness)
        # Удаление обрабатывается из MainWindow (через id карты).

        self._update()

    def _color_css(self) -> str:
        r = int(self.strip.get("r") or 0)
        g = int(self.strip.get("g") or 0)
        b = int(self.strip.get("b") or 0)
        return f"rgb({r}, {g}, {b})"

    def _update(self):
        self.nameEdit.setText(self.strip.get("name") or "")
        self.powerBtn.setText("Светить" if self.strip.get("power") else "Выключить")
        self.brightSlider.setValue(int(self.strip.get("bright") or 0))
        self.brightValue.setText(str(int(self.strip.get("bright") or 0)))
        col = QColor(int(self.strip.get("r") or 0), int(self.strip.get("g") or 0), int(self.strip.get("b") or 0))
        self.swatch.setStyleSheet(
            f"background-color: {col.name()}; border-radius: 12px; border: 1px solid rgba(255,255,255,0.2);"
        )
        self.rgbLabel.setText(f"#{col.name()[1:].upper()}")

    def _on_power(self):
        self.strip["power"] = not bool(self.strip.get("power"))
        send_strip(self.strip, "power")
        self._update()

    def _on_color(self):
        col = QColorDialog.getColor(QColor(int(self.strip.get("r") or 0), int(self.strip.get("g") or 0), int(self.strip.get("b") or 0)), self, "Цвет ленты")
        if col.isValid():
            self.strip["r"] = col.red()
            self.strip["g"] = col.green()
            self.strip["b"] = col.blue()
            send_strip(self.strip, "color")
            self._update()

    def _on_brightness(self):
        val = self.brightSlider.value()
        self.strip["bright"] = val
        send_strip(self.strip, "brightness")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LED Hub — pretty")
        self.setMinimumSize(760, 900)
        self.setStyleSheet(
            """
            QMainWindow { background: #0b0b10; }
            QWidget#centralWidget { background: #0b0b10; }
            """
        )
        central = QWidget()
        self.setCentralWidget(central)
        self.mainLayout = QVBoxLayout(central)
        self.mainLayout.setContentsMargins(24, 24, 24, 24)
        self.mainLayout.setSpacing(18)

        self.kicker = QLabel("ESP32-S3 · LEDnetWF")
        self.title = QLabel("LED&nbsp;Hub")
        self.sub = QLabel("две ленты, тёмная сцена и плавные сцены")
        header = QVBoxLayout()
        header.addWidget(self.kicker)
        header.addWidget(self.title)
        header.addWidget(self.sub)
        self.mainLayout.addLayout(header)

        self.stripsScroll = QScrollArea()
        self.stripsContainer = QWidget()
        self.stripsLayout = QVBoxLayout(self.stripsContainer)
        self.stripsScroll.setWidget(self.stripsContainer)
        self.stripsScroll.setWidgetResizable(True)
        self.mainLayout.addWidget(self.stripsScroll)

        self.addStripBtn = QPushButton("+ Добавить ленту")
        self.addStripBtn.clicked.connect(self.addStrip)
        self.mainLayout.addWidget(self.addStripBtn)

        self.scenesTitle = QLabel("Сцены")
        self.sceneName = QLineEdit()
        self.sceneName.setPlaceholderText("Название сцены")
        self.saveSceneBtn = QPushButton("Сохранить сцену")
        self.saveSceneBtn.clicked.connect(self.saveScene)
        self.scenesContainer = QWidget()
        self.scenesLayout = QVBoxLayout(self.scenesContainer)
        self.mainLayout.addWidget(self.scenesTitle)
        self.mainLayout.addWidget(self.sceneName)
        self.mainLayout.addWidget(self.saveSceneBtn)
        self.mainLayout.addWidget(self.scenesContainer)

        self.stripCards = []
        self._buildStrips()

        self.setStyleSheet(
            """
            QMainWindow { background: #0b0b10; }
            QWidget#centralWidget { background: #0b0b10; }
            QLabel { color: #f5f2ea; }
            QPushButton {
                background: linear-gradient(135deg, #f5b04c, #ff7a18);
                border: none;
                color: #1b1408;
                border-radius: 999px;
                padding: 10px 16px;
                font-weight: 700;
            }
            QPushButton.off { background: rgba(255, 255, 255, 0.10); color: #f5f2ea; }
            QLineEdit {
                background: rgba(255, 255, 255, 0.06);
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 12px;
                padding: 8px 10px;
                color: #f5f2ea;
            }
            QSlider::groove:horizontal { height: 6px; background: rgba(255,255,255,0.12); border-radius: 999px; }
            QSlider::handle:horizontal { background: #ff7a18; border-radius: 999px; width: 20px; height: 20px; }
            """
        )

    def _buildStrips(self):
        while self.stripsLayout.count():
            item = self.stripsLayout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self.stripCards = []
        for strip in STRIPS:
            card = StripCard(strip, self.stripsContainer)
            self.stripsLayout.addWidget(card)
            self.stripCards.append({"id": int(strip.get("id")), "card": card, "strip": strip})
            card.removeBtn.clicked.connect(lambda card=card, sid=int(strip.get("id")): self.removeStrip(sid))
        if not self.stripCards:
            self.addStrip()

    def addStrip(self):
        strip = new_strip()
        STRIPS.append(strip)
        card = StripCard(strip, self.stripsContainer)
        self.stripsLayout.addWidget(card)
        self.stripCards.append({"id": int(strip.get("id")), "card": card, "strip": strip})
        card.removeBtn.clicked.connect(lambda card=card, sid=int(strip.get("id")): self.removeStrip(sid))

    def removeStrip(self, sid: int):
        for i, entry in enumerate(self.stripCards):
            if int(entry["id"]) == sid:
                self.stripCards[i]["card"].setParent(None)
                del self.stripCards[i]
                if not self.stripCards:
                    self.addStrip()
                return True
        return False

    def saveScene(self):
        name = self.sceneName.text().strip() or "Сцена"
        scene = {
            "id": int(time.time() * 1000),
            "name": name,
            "created": datetime.now().isoformat(),
            "strips": clone_strips(),
        }
        SCENES.append(scene)
        row = QWidget()
        rowLayout = QHBoxLayout(row)
        rowLayout.setContentsMargins(0, 0, 0, 0)
        rowLayout.addWidget(QLabel(scene["name"], self.scenesContainer))
        applyBtn = QPushButton("Применить", self.scenesContainer)
        delBtn = QPushButton("Удалить", self.scenesContainer)
        rowLayout.addWidget(applyBtn)
        rowLayout.addWidget(delBtn)
        self.scenesContainer.layout().addWidget(row, 0, Qt.Bottom)

    def applyScene(self, sid: int):
        scene = next((s for s in SCENES if int(s.get("id")) == sid), None)
        if scene is None:
            return
        for s in STRIPS:
            for sc in scene.get("strips") or []:
                if int(sc.get("id")) == int(s.get("id")):
                    s.update(sc)
        for s in STRIPS:
            if s.get("gui_target"):
                send_strip(s, "power")
                send_strip(s, "color")
                send_strip(s, "brightness")

    def deleteScene(self, sid: int):
        global SCENES
        before = len(SCENES)
        SCENES = [s for s in SCENES if int(s.get("id")) != sid]
        if len(SCENES) == before:
            return False
        return True


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    main()
