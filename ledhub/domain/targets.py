"""Разрешение целей сценариев (all / mac:<mac> / node:<N>:<S>) в индексы слотов."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def resolve_targets(slots: Sequence[Any], targets: Sequence[str]) -> list[int]:
    """Возвращает 1-based индексы слотов для доступных (node_online) целей без дублей."""
    result: list[int] = []

    def _add(index: int) -> None:
        if index not in result:
            result.append(index)

    for target in targets:
        if not isinstance(target, str):
            continue
        key = target.lower()
        if key == "all":
            for index, slot in enumerate(slots, start=1):
                if slot.node_online:
                    _add(index)
        elif key.startswith("mac:"):
            mac = key[4:]
            for index, slot in enumerate(slots, start=1):
                if slot.mac.lower() == mac and slot.node_online:
                    _add(index)
        elif key.startswith("node:"):
            parts = key.split(":")
            if len(parts) != 3:
                continue
            try:
                node_id = int(parts[1])
                strip_id = int(parts[2])
            except ValueError:
                continue
            for index, slot in enumerate(slots, start=1):
                if (
                    slot.node == node_id
                    and slot.strip == strip_id
                    and slot.node_online
                ):
                    _add(index)
    return result
