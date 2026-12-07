"""Выбор COM-порта и оценка «похожести» на нашу плату.

Чистые функции: на вход список портов (как из pyserial), на выход порядок
попыток подключения. Никакого serial и UI.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

KNOWN_VIDS = frozenset((0x303A, 0x1A86, 0x10C4, 0x0403))
NATIVE_VID = 0x303A

REJECT_WORDS = ("bluetooth", "communications port")
BONUS_TOKENS = (
    "esp32",
    "espressif",
    "usb jtag",
    "usb serial",
    "cdc",
    "ch340",
    "ch341",
    "ch342",
    "ch343",
    "cp210",
)


@dataclass(frozen=True)
class PortInfo:
    """Минимум сведений о порте, нужный для оценки."""

    device: str
    description: str = ""
    manufacturer: str = ""
    product: str = ""
    vid: int | None = None
    pid: int | None = None

    def search_text(self) -> str:
        return " ".join(
            part.lower() for part in (self.description, self.manufacturer, self.product) if part
        )


def port_score(port: PortInfo) -> int:
    """Баллы «наша ли это плата». -100 — заведомо не она."""
    text = port.search_text()
    if any(word in text for word in REJECT_WORDS):
        return -100
    score = 0
    if port.vid == NATIVE_VID:
        score += 30
    elif port.vid in KNOWN_VIDS:
        score += 10
    for token in BONUS_TOKENS:
        if token in text:
            score += 5
    return score


def candidate_order(
    ports: Sequence[PortInfo],
    forced: str | None = None,
    last_port: str | None = None,
) -> list[str]:
    """Порядок попыток: forced, last_port, затем остальные по убыванию оценки."""
    plausible = [port for port in ports if port_score(port) >= 0]
    plausible.sort(key=port_score, reverse=True)

    order: list[str] = []
    seen: set[str] = set()
    for device in (forced, last_port, *(port.device for port in plausible)):
        if device and device not in seen:
            seen.add(device)
            order.append(device)
    return order
