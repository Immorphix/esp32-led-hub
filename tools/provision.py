#!/usr/bin/env python3
"""Провижининг узлов LED Hub: nodeid + проверка через шлюз.

Примеры:
    python tools/provision.py --node COM(N)=1 --node COM(N)=2 --gateway COM(N)

Скрипт сам подбирает скорость (в NVS платы могла сохраниться 921600),
после `nodeid N` перезагружает узел (HelloAck берёт id из NVS при старте)
и затем просит шлюз показать таблицу узлов.
"""

from __future__ import annotations

import argparse
import sys
import time

import serial

BAUDS = (115200, 921600, 2000000, 460800, 230400, 57600, 1500000)
BOOT_WAIT = 2.0
READ_SLICE = 0.2


def read_for(ser: serial.Serial, seconds: float) -> str:
    """Читает всё, что придёт за указанное время."""
    deadline = time.monotonic() + seconds
    buf = bytearray()
    while time.monotonic() < deadline:
        chunk = ser.read(ser.in_waiting or 1)
        if chunk:
            buf.extend(chunk)
    return buf.decode("utf-8", "replace")


def read_until(ser: serial.Serial, markers: tuple[str, ...], timeout: float) -> str:
    """Читает до появления любого маркера или таймаута."""
    deadline = time.monotonic() + timeout
    text = ""
    while time.monotonic() < deadline:
        chunk = ser.read(ser.in_waiting or 1)
        if not chunk:
            continue
        text += chunk.decode("utf-8", "replace")
        if any(marker in text for marker in markers):
            break
    return text


def open_board(port: str) -> tuple[serial.Serial, int]:
    """Открывает порт и ждёт ответ на ping, перебирая скорости."""
    problems: list[str] = []
    for baud in BAUDS:
        try:
            ser = serial.Serial(port, baud, timeout=0.2, write_timeout=0.5)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{baud}: {exc}")
            continue
        try:
            # CH343: DTR->GPIO0, RTS->EN. DTR=False + импульс RTS
            # гарантируют обычную загрузку, а не DOWNLOAD-режим.
            ser.dtr = False
            ser.rts = True
            time.sleep(0.15)
            ser.rts = False
            time.sleep(BOOT_WAIT)
            ser.reset_input_buffer()
            for _ in range(5):
                ser.write(b"ping\n")
                ser.flush()
                text = read_for(ser, 0.35)
                if "[PONG]" in text or "[READY]" in text:
                    ser.reset_input_buffer()
                    return ser, baud
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{baud}: {exc}")
        try:
            ser.close()
        except Exception:  # noqa: BLE001
            pass
    raise SystemExit(f"{port}: плата не ответила. Попытки: {'; '.join(problems)}")


def send_command(ser: serial.Serial, command: str, markers: tuple[str, ...], timeout: float = 2.0) -> str:
    ser.reset_input_buffer()
    ser.write((command + "\n").encode("utf-8"))
    ser.flush()
    return read_until(ser, markers, timeout)


def provision_node(port: str, node_id: int) -> bool:
    print(f"\n== Узел {port} -> nodeid {node_id} ==")
    ser, baud = open_board(port)
    print(f"   скорость: {baud}")
    try:
        out = send_command(ser, f"nodeid {node_id}", ("[OK] nodeid", "[ERR]"))
        print("   " + out.strip().replace("\r", ""))
        if f"[OK] nodeid {node_id}" not in out:
            print("   ОШИБКА: прошивка не подтвердила nodeid")
            return False

        out = send_command(ser, "ver", ("[VERSION]",))
        print("   " + out.strip().replace("\r", ""))

        # HelloAck берёт id из registry, который читает NVS только при старте.
        send_command(ser, "reboot", ("[REBOOT]",), timeout=1.0)
        boot = read_for(ser, 4.0)
        ready = [line for line in boot.splitlines() if "[READY]" in line]
        if ready:
            print("   " + ready[-1].strip())
        if f"node id={node_id}" not in boot:
            print("   ВНИМАНИЕ: в [READY] не найден ожидаемый node id")
            return False
        return True
    finally:
        ser.close()


def check_gateway(port: str) -> bool:
    print(f"\n== Шлюз {port}: таблица узлов ==")
    ser, baud = open_board(port)
    print(f"   скорость: {baud}")
    try:
        out = send_command(ser, "status", ("[STATUS]",), timeout=2.0)
        print("   " + out.strip().replace("\r", ""))

        time.sleep(2.0)  # даём пройти паре циклов HELLO
        ser.reset_input_buffer()
        ser.write(b"nodes\n")
        ser.flush()
        out = read_until(ser, ("[NODES]",), 2.0) + read_for(ser, 0.8)
        for line in out.splitlines():
            line = line.rstrip()
            if line.startswith("[NODES]") or line.strip().startswith("#"):
                print("   " + line)

        online = 0
        for line in out.splitlines():
            if line.strip().startswith("#") and "ONLINE" in line:
                online += 1
        print(f"   ONLINE-узлов: {online}")
        return online >= 2
    finally:
        ser.close()


def parse_node_args(values: list[str]) -> list[tuple[str, int]]:
    result: list[tuple[str, int]] = []
    for value in values:
        port, _, raw_id = value.partition("=")
        if not port or not raw_id.isdigit():
            raise SystemExit(f"--node ожидает PORT=ID, получено: {value}")
        node_id = int(raw_id)
        if not 1 <= node_id <= 8:
            raise SystemExit(f"nodeid должен быть 1..8, получено: {node_id}")
        result.append((port, node_id))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Провижининг узлов LED Hub")
    parser.add_argument("--node", action="append", default=[], metavar="PORT=ID")
    parser.add_argument("--gateway", metavar="PORT")
    args = parser.parse_args()

    nodes = parse_node_args(args.node)
    if not nodes and not args.gateway:
        parser.error("нужен хотя бы --node PORT=ID или --gateway PORT")

    ok = True
    for port, node_id in nodes:
        ok = provision_node(port, node_id) and ok
    if args.gateway:
        ok = check_gateway(args.gateway) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
