#!/usr/bin/env python3
"""Настройка STA-подключения шлюза к домашнему Wi-Fi.

Пароль вводится локально через getpass и в чат/логи не попадает.
Пример:
    python tools/set_wifi.py --port COM(N)
    python tools/set_wifi.py --port COM(N) --status
    python tools/set_wifi.py --port COM(N) --off
"""

from __future__ import annotations

import argparse
import getpass
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from provision import open_board, send_command  # noqa: E402

CONNECT_TIMEOUT = 20.0


def wait_connected(ser, timeout: float, seed: str = "") -> tuple[bool, str]:
    """Читает лог до connected/фатального статуса или таймаута."""
    deadline = time.monotonic() + timeout
    text = seed

    def verdict(buf: str) -> bool | None:
        if "[WIFI] connected" in buf:
            return True
        if "[WIFI] status=1" in buf or "[WIFI] status=4" in buf:
            return False
        return None

    state = verdict(text)
    while state is None and time.monotonic() < deadline:
        chunk = ser.read(ser.in_waiting or 1)
        if not chunk:
            continue
        text += chunk.decode("utf-8", "replace")
        state = verdict(text)
    return bool(state), text


def main() -> int:
    parser = argparse.ArgumentParser(description="STA Wi-Fi для шлюза LED Hub")
    parser.add_argument("--port", required=True, help="COM-порт шлюза (номер смотрите в диспетчере устройств)")
    parser.add_argument("--ssid", help="SSID 2.4 ГГц (иначе спросит)")
    parser.add_argument("--status", action="store_true", help="показать состояние STA")
    parser.add_argument("--off", action="store_true", help="отключить и стереть сеть")
    args = parser.parse_args()

    ser, baud = open_board(args.port)
    print(f"Порт {args.port} @ {baud} бод")
    try:
        if args.status:
            print(send_command(ser, "wifi", ("[WIFI]",), timeout=1.5).strip())
            return 0
        if args.off:
            print(send_command(ser, "wifi off", ("[WIFI] off", "[ERR]"), timeout=2.0).strip())
            return 0

        # Пробелы в SSID/пароле не тримятся: они могут быть частью значения.
        ssid = args.ssid or input("SSID 2.4 ГГц: ")
        password = getpass.getpass("Пароль Wi-Fi (не отображается): ")
        # Пробелы по краям значения сохраняем, но ввод из одних пробелов — ошибка.
        if not ssid.strip() or not password:
            print("SSID и пароль обязательны")
            return 1

        answer = send_command(ser, f"wifi ssid {ssid}", ("[WIFI] ssid saved", "[ERR]"), timeout=2.0)
        print(answer.strip())
        if "[WIFI] ssid saved" not in answer:
            print("SSID не сохранён")
            return 1

        answer = send_command(ser, f"wifi pass {password}", ("[WIFI] pass saved", "[ERR]"), timeout=2.0)
        print(answer.strip())
        if "[WIFI] pass saved" not in answer:
            print("Пароль не сохранён")
            return 1

        print("Ожидаю подключения (до 20 с)…")
        connected, text = wait_connected(ser, CONNECT_TIMEOUT, seed=answer)
        for line in text.splitlines():
            if "[WIFI]" in line or "[AP]" in line:
                print(line)
        if not connected:
            print("Подключение не подтверждено. Проверь SSID, пароль и что сеть 2,4 ГГц.")
            return 1
        return 0
    finally:
        try:
            ser.dtr = False
            ser.rts = False
        except Exception:  # noqa: BLE001
            pass
        ser.close()


if __name__ == "__main__":
    raise SystemExit(main())
