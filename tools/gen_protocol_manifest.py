#!/usr/bin/env python3
"""Генерирует/проверяет docs/protocol_manifest.json из заголовков прошивки.

Манифест — контракт между прошивкой и приложением/тестами: версия протокола,
размеры кадра/структур, значения enum'ов. При изменении этих констант в
firmware/src нужно перегенерировать манифест (`--write`), иначе pytest упадёт.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_H = ROOT / "firmware" / "src" / "config.h"
FRAME_H = ROOT / "firmware" / "src" / "proto" / "frame.h"
MANIFEST_PATH = ROOT / "docs" / "protocol_manifest.json"


def _define_int(text: str, name: str) -> int:
    m = re.search(rf"^\s*#define\s+{re.escape(name)}\s+(\d+)\b", text, re.M)
    if not m:
        raise ValueError(f"не найдено #define {name} в {CONFIG_H}")
    return int(m.group(1))


def _define_str(text: str, name: str) -> str:
    m = re.search(rf'^\s*#define\s+{re.escape(name)}\s+"([^"]*)"', text, re.M)
    if not m:
        raise ValueError(f"не найдено #define {name} в {CONFIG_H}")
    return m.group(1)


def _constexpr_int(text: str, name: str) -> int:
    m = re.search(
        rf"^\s*constexpr\s+(?:int|uint8_t|uint16_t|uint32_t|size_t)\s+{re.escape(name)}\s*=\s*(\d+)\s*;",
        text,
        re.M,
    )
    if not m:
        raise ValueError(f"не найдено constexpr {name}")
    return int(m.group(1))


def _enum(text: str, name: str) -> dict[str, int]:
    m = re.search(
        rf"enum class {re.escape(name)}\s*:\s*uint8_t\s*\{{(.*?)\}};", text, re.S
    )
    if not m:
        raise ValueError(f"не найден enum class {name} в {FRAME_H}")
    body = re.sub(r"//.*", "", m.group(1))
    result: dict[str, int] = {}
    value = 0
    for part in body.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            key, raw = (item.strip() for item in part.split("=", 1))
            value = int(raw, 0)
        else:
            key = part
        result[key] = value
        value += 1
    return result


def _static_assert_sizes(text: str) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for m in re.finditer(r"static_assert\(\s*sizeof\((\w+)\)\s*==\s*(\d+)\s*,", text):
        sizes[m.group(1)] = int(m.group(2))
    if not sizes:
        raise ValueError(f"не найдено static_assert(sizeof(...)) в {FRAME_H}")
    return dict(sorted(sizes.items()))


def build_manifest() -> dict:
    config = CONFIG_H.read_text(encoding="utf-8")
    frame = FRAME_H.read_text(encoding="utf-8")
    return {
        "fw_version": _define_str(config, "FW_VERSION"),
        "proto_version": _define_int(config, "PROTO_VERSION"),
        "strip_count": _constexpr_int(config, "STRIP_COUNT"),
        "espnow_max_nodes": _constexpr_int(config, "ESPNOW_MAX_NODES"),
        "frame": {
            "header_size": _constexpr_int(frame, "FRAME_HEADER_SIZE"),
            "max_payload": _constexpr_int(frame, "FRAME_MAX_PAYLOAD"),
            "crc_size": _constexpr_int(frame, "FRAME_CRC_SIZE"),
            "crc16_ccitt_check_123456789": 0x29B1,
        },
        "msg_types": _enum(frame, "MsgType"),
        "cmd_kinds": _enum(frame, "CmdKind"),
        "payload_sizes": _static_assert_sizes(frame),
    }


def dump_manifest(manifest: dict) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="перезаписать docs/protocol_manifest.json",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="только проверить соответствие манифеста (код возврата 1 при расхождении)",
    )
    args = parser.parse_args(argv)
    manifest = build_manifest()
    text = dump_manifest(manifest)
    if args.write:
        MANIFEST_PATH.write_text(text, encoding="utf-8")
        print(f"записан {MANIFEST_PATH}")
        return 0
    if not MANIFEST_PATH.exists():
        print(f"{MANIFEST_PATH} отсутствует; запустите с --write", file=sys.stderr)
        return 1
    current = MANIFEST_PATH.read_text(encoding="utf-8")
    if current != text:
        print(
            f"{MANIFEST_PATH} устарел; запустите python tools/gen_protocol_manifest.py --write",
            file=sys.stderr,
        )
        return 1
    if args.check:
        print("protocol_manifest.json в синхроне с прошивкой")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
