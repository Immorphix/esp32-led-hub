#!/usr/bin/env python3
"""Настройка STA-подключения шлюза к домашнему Wi-Fi.

Пароль вводится локально через getpass и в чат/логи не попадает.
Пример:
    python tools/set_wifi.py --port COM7
    python tools/set_wifi.py --port COM7 --status
    python tools/set_wifi.py --port COM7 --off
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from provision import open_board, read_for, send_command  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="STA Wi-Fi для шлюза LED Hub")
    parser.add_argument("--port", default="COM7")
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
            print(send_command(ser, "wifi off", ("[WIFI]",), timeout=2.0).strip())
            return 0

        ssid = args.ssid or input("SSID 2.4 ГГц: ").strip()
        password = getpass.getpass("Пароль Wi-Fi (не отображается): ")
        if not ssid or not password:
            print("SSID и пароль обязательны")
            return 1

        answer = send_command(ser, f"wifi ssid {ssid}", ("[WIFI]",), timeout=2.0)
        print(answer.strip())
        answer = send_command(ser, f"wifi pass {password}", ("[WIFI]",), timeout=2.0)
        print(answer.strip())

        print("Ожидаю подключения (до 20 с)…")
        text = read_for(ser, 20.0)
        for line in text.splitlines():
            if "[WIFI]" in line or "[AP]" in line:
                print(line)
        if "connected" not in text:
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
