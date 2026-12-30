#!/usr/bin/env python3
"""Сборка релизных ассетов LED Hub (только stdlib).

Вариант B: модель Vosk НЕ входит в основной zip приложения — приложение
скачивает её само (см. ledhub/voice/model_manager.py). Модель раздаётся
отдельным ассетом vosk-model-small-ru-0.22.zip, собранным из пользовательского
кэша (LEDHUB_MODELS_DIR / LOCALAPPDATA\\LEDHub\\models / ~/.local/share).

Использование:
    python tools/make_release.py [--version X.Y.Z] [--out-dir DIR] ...
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING_DIR = ROOT / "packaging"
MODEL_NAME = "vosk-model-small-ru-0.22"

_CHUNK_SIZE = 1024 * 1024  # 1 МБ


def sha256_file(path: Path) -> str:
    """SHA-256 файла, читаемого потоково чанками по 1 МБ."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while True:
            chunk = stream.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def default_boot_app0() -> Path:
    """Путь к boot_app0.bin из пакетов PlatformIO (framework-arduinoespressif32)."""
    return (
        Path.home()
        / ".platformio"
        / "packages"
        / "framework-arduinoespressif32"
        / "tools"
        / "partitions"
        / "boot_app0.bin"
    )


def default_model_dir() -> Path:
    """Каталог модели Vosk: LEDHUB_MODELS_DIR, иначе LOCALAPPDATA, иначе ~/.local/share."""
    env_value = os.environ.get("LEDHUB_MODELS_DIR")
    if env_value:
        return Path(env_value) / MODEL_NAME
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        return Path(local_appdata) / "LEDHub" / "models" / MODEL_NAME
    return Path.home() / ".local" / "share" / "LEDHub" / "models" / MODEL_NAME


def read_fw_version() -> str:
    """Версия прошивки из firmware/src/config.h (#define FW_VERSION "...")."""
    config_path = ROOT / "firmware" / "src" / "config.h"
    match = re.search(r'#define FW_VERSION "([^"]+)"', config_path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"Не найдена версия прошивки (FW_VERSION) в {config_path}")
    return match.group(1)


def _is_excluded_app_part(part: str) -> bool:
    """Компоненты пути, которые не должны попасть в основной zip приложения."""
    return part == "led_hub_config.json" or part.startswith("vosk-model") or part == "__pycache__"


def build_app_zip(dist_dir: Path, out_zip: Path, packaging_dir: Path = PACKAGING_DIR) -> dict:
    """Собирает основной zip приложения (onedir-сборка PyInstaller), БЕЗ модели Vosk."""
    exe_path = dist_dir / "LED_Hub.exe"
    internal_dir = dist_dir / "_internal"
    if not exe_path.is_file():
        raise FileNotFoundError(
            f"Не найден исполняемый файл {exe_path}. Сначала соберите приложение: build_exe.bat"
        )
    if not internal_dir.is_dir():
        raise FileNotFoundError(
            f"Не найден каталог {internal_dir}. Сначала соберите приложение: build_exe.bat"
        )

    readme_start = packaging_dir / "README_START.txt"
    notices = packaging_dir / "THIRD_PARTY_NOTICES.txt"
    for path in (readme_start, notices):
        if not path.is_file():
            raise FileNotFoundError(f"Не найден файл {path}, необходимый для релизной упаковки.")

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(exe_path, "LED_Hub/LED_Hub.exe")
        file_count += 1
        for path in sorted(internal_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(dist_dir)
            if any(_is_excluded_app_part(part) for part in rel.parts):
                continue
            archive.write(path, f"LED_Hub/{rel.as_posix()}")
            file_count += 1
        archive.write(readme_start, "LED_Hub/README_START.txt")
        archive.write(notices, "LED_Hub/THIRD_PARTY_NOTICES.txt")
        file_count += 2

    return {"size": out_zip.stat().st_size, "sha256": sha256_file(out_zip), "files": file_count}


def build_model_zip(model_dir: Path, out_zip: Path, packaging_dir: Path = PACKAGING_DIR) -> dict:
    """Собирает отдельный zip с моделью Vosk (корневая папка — константа MODEL_NAME)."""
    for sub in ("am", "conf"):
        if not (model_dir / sub).is_dir():
            raise FileNotFoundError(
                f"Каталог модели неполный: отсутствует {model_dir / sub}. "
                "Установите модель Vosk (приложение скачает её автоматически или "
                "python tools/download_vosk_model.py)."
            )
    notices = packaging_dir / "THIRD_PARTY_NOTICES.txt"
    if not notices.is_file():
        raise FileNotFoundError(f"Не найден файл {notices}, необходимый для релизной упаковки.")

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(model_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(model_dir)
            archive.write(path, f"{MODEL_NAME}/{rel.as_posix()}")
            file_count += 1
        archive.write(notices, f"{MODEL_NAME}/THIRD_PARTY_NOTICES.txt")
        file_count += 1

    return {"size": out_zip.stat().st_size, "sha256": sha256_file(out_zip), "files": file_count}


def build_firmware_zip(env_dir: Path, out_zip: Path, boot_app0: Path, flash_readme: Path) -> dict:
    """Собирает плоский zip прошивки (bootloader + partitions + firmware + README_FLASH.txt)."""
    required = ("bootloader.bin", "partitions.bin", "firmware.bin", "firmware.factory.bin")
    for name in required:
        if not (env_dir / name).is_file():
            raise FileNotFoundError(
                f"Не найден файл прошивки {env_dir / name}. Соберите прошивку PlatformIO."
            )
    if not boot_app0.is_file():
        raise FileNotFoundError(f"Не найден boot_app0.bin: {boot_app0}")
    if not flash_readme.is_file():
        raise FileNotFoundError(f"Не найден README_FLASH.txt: {flash_readme}")

    entries = (
        (env_dir / "bootloader.bin", "bootloader.bin"),
        (boot_app0, "boot_app0.bin"),
        (env_dir / "partitions.bin", "partitions.bin"),
        (env_dir / "firmware.bin", "firmware.bin"),
        (env_dir / "firmware.factory.bin", "firmware.factory.bin"),
        (flash_readme, "README_FLASH.txt"),
    )

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for source, arcname in entries:
            archive.write(source, arcname)

    return {
        "size": out_zip.stat().st_size,
        "sha256": sha256_file(out_zip),
        "files": len(entries),
    }


def make_release(
    version: str,
    out_dir: Path,
    dist_dir: Path,
    firmware_dir: Path,
    model_dir: Path,
    boot_app0: Path,
    packaging_dir: Path = PACKAGING_DIR,
) -> dict:
    """Собирает все релизные ассеты и release_manifest.json; возвращает manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)

    flash_readme = packaging_dir / "README_FLASH.txt"
    if not flash_readme.is_file():
        raise FileNotFoundError(f"Не найден файл {flash_readme}, необходимый для zip прошивок.")

    assets: dict[str, dict] = {}

    app_zip_name = f"ledhub-{version}-windows-x64.zip"
    assets[app_zip_name] = build_app_zip(dist_dir, out_dir / app_zip_name, packaging_dir)

    model_zip_name = f"{MODEL_NAME}.zip"
    assets[model_zip_name] = build_model_zip(model_dir, out_dir / model_zip_name, packaging_dir)

    for role in ("gateway", "node", "allinone"):
        fw_zip_name = f"ledhub-{version}-{role}.zip"
        assets[fw_zip_name] = build_firmware_zip(
            firmware_dir / role, out_dir / fw_zip_name, boot_app0, flash_readme
        )

    manifest = {"version": version, "assets": assets}
    manifest_path = out_dir / "release_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return manifest


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Сборка релизных ассетов LED Hub (приложение, модель Vosk, прошивки)."
    )
    parser.add_argument(
        "--version",
        help="Версия релиза; по умолчанию берётся из firmware/src/config.h.",
    )
    parser.add_argument(
        "--out-dir",
        help="Каталог для ассетов; по умолчанию <temp>/ledhub-release-<version>.",
    )
    parser.add_argument(
        "--dist-dir",
        help="Каталог onedir-сборки PyInstaller; по умолчанию dist/LED_Hub.",
    )
    parser.add_argument(
        "--firmware-dir",
        help="Каталог сборки прошивок PlatformIO; по умолчанию firmware/.pio/build.",
    )
    parser.add_argument("--model-dir", help="Каталог модели Vosk (по умолчанию — пользовательский кэш).")
    parser.add_argument("--boot-app0", help="Путь к boot_app0.bin из PlatformIO.")
    parser.add_argument(
        "--packaging-dir",
        help="Каталог с packaging-файлами (README_START, THIRD_PARTY_NOTICES, README_FLASH).",
    )
    args = parser.parse_args(argv)

    try:
        version = args.version or read_fw_version()
        out_dir = Path(args.out_dir) if args.out_dir else Path(tempfile.gettempdir()) / f"ledhub-release-{version}"
        dist_dir = Path(args.dist_dir) if args.dist_dir else ROOT / "dist" / "LED_Hub"
        firmware_dir = Path(args.firmware_dir) if args.firmware_dir else ROOT / "firmware" / ".pio" / "build"
        model_dir = Path(args.model_dir) if args.model_dir else default_model_dir()
        boot_app0 = Path(args.boot_app0) if args.boot_app0 else default_boot_app0()
        packaging_dir = Path(args.packaging_dir) if args.packaging_dir else PACKAGING_DIR

        manifest = make_release(
            version, out_dir, dist_dir, firmware_dir, model_dir, boot_app0, packaging_dir
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1

    for asset_name, info in manifest["assets"].items():
        print(f"{asset_name} {info['size']} {info['sha256']}")
    print(out_dir / "release_manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
