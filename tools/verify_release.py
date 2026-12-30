#!/usr/bin/env python3
"""Проверка релизных ассетов LED Hub по release_manifest.json (только stdlib).

Проверяет наличие и целостность четырёх ассетов (приложение, модель Vosk,
прошивки gateway/node), состав zip-архивов и при желании запускает
LED_Hub.exe --smoke.

Использование:
    python tools/verify_release.py --manifest <каталог>/release_manifest.json [--no-smoke]
    python tools/verify_release.py --dir <каталог> --version X.Y.Z [--no-smoke]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil  # noqa: F401 — заявленный набор зависимостей скрипта
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

_CHUNK_SIZE = 1024 * 1024  # 1 МБ
_MODEL_NAME = "vosk-model-small-ru-0.22"
_SMOKE_TIMEOUT = 40
_OUTPUT_LIMIT = 500


class ReleaseVerifyError(RuntimeError):
    """Ошибка проверки релизных ассетов."""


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


def _decode(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


def _clip(text: str, limit: int = _OUTPUT_LIMIT) -> str:
    text = text.strip()
    if len(text) > limit:
        return text[:limit] + "..."
    return text


def _assert_safe_names(names: list[str]) -> None:
    """Все имена в zip должны быть относительными и без компонента '..'."""
    for name in names:
        if not name or name.startswith(("/", "\\")) or "\\" in name:
            raise ReleaseVerifyError(f"Небезопасное имя в архиве: {name!r}")
        if ".." in name.split("/"):
            raise ReleaseVerifyError(f"Небезопасное имя в архиве: {name!r}")


def _open_zip(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ReleaseVerifyError(f"Не удалось открыть zip {path.name}: {exc}") from exc


def _verify_asset_file(path: Path, info: object) -> None:
    """Файл существует, размер и sha256 совпадают с манифестом, zip цел."""
    if not isinstance(info, dict):
        raise ReleaseVerifyError(f"Манифест: некорректная запись об ассете {path.name}")
    if not path.is_file():
        raise ReleaseVerifyError(f"Ассет не найден: {path}")
    expected_size = info.get("size")
    actual_size = path.stat().st_size
    if expected_size != actual_size:
        raise ReleaseVerifyError(
            f"{path.name}: размер не совпал (манифест {expected_size}, факт {actual_size})"
        )
    expected_sha = info.get("sha256")
    actual_sha = sha256_file(path)
    if expected_sha != actual_sha:
        raise ReleaseVerifyError(
            f"{path.name}: sha256 не совпал (манифест {expected_sha}, факт {actual_sha})"
        )
    with _open_zip(path) as archive:
        bad = archive.testzip()
    if bad is not None:
        raise ReleaseVerifyError(f"{path.name}: повреждённая запись в zip: {bad}")


def _check_app_zip(path: Path) -> None:
    """Состав основного zip приложения (Windows)."""
    with _open_zip(path) as archive:
        names = archive.namelist()
    _assert_safe_names(names)
    if "LED_Hub/LED_Hub.exe" not in names:
        raise ReleaseVerifyError(f"{path.name}: нет LED_Hub/LED_Hub.exe")
    if not any(n.startswith("LED_Hub/_internal/") and not n.endswith("/") for n in names):
        raise ReleaseVerifyError(f"{path.name}: нет файлов в LED_Hub/_internal/")
    for required in ("LED_Hub/README_START.txt", "LED_Hub/THIRD_PARTY_NOTICES.txt"):
        if required not in names:
            raise ReleaseVerifyError(f"{path.name}: нет {required}")
    for forbidden in ("led_hub_config.json", "vosk-model", "__pycache__"):
        for name in names:
            if forbidden in name:
                raise ReleaseVerifyError(
                    f"{path.name}: в архиве запрещённый компонент {forbidden!r}: {name!r}"
                )


def _check_model_zip(path: Path) -> None:
    """Состав zip с моделью Vosk."""
    with _open_zip(path) as archive:
        names = archive.namelist()
    _assert_safe_names(names)
    prefix = f"{_MODEL_NAME}/"
    for name in names:
        if not name.startswith(prefix):
            raise ReleaseVerifyError(f"{path.name}: имя {name!r} вне корня {prefix!r}")
    for subdir in ("am", "conf"):
        if not any(n.startswith(prefix + subdir + "/") and not n.endswith("/") for n in names):
            raise ReleaseVerifyError(f"{path.name}: нет файлов в {prefix}{subdir}/")
    if prefix + "THIRD_PARTY_NOTICES.txt" not in names:
        raise ReleaseVerifyError(f"{path.name}: нет {prefix}THIRD_PARTY_NOTICES.txt")


def _check_firmware_zip(path: Path) -> None:
    """Состав zip прошивки: плоский архив с обязательными файлами."""
    with _open_zip(path) as archive:
        names = archive.namelist()
    _assert_safe_names(names)
    for name in names:
        if "/" in name:
            raise ReleaseVerifyError(f"{path.name}: архив прошивки не плоский: {name!r}")
    required = (
        "bootloader.bin",
        "boot_app0.bin",
        "partitions.bin",
        "firmware.bin",
        "firmware.factory.bin",
        "README_FLASH.txt",
    )
    for name in required:
        if name not in names:
            raise ReleaseVerifyError(f"{path.name}: нет обязательного файла {name}")


def _run_smoke(app_zip: Path) -> None:
    """Распаковать windows-zip во временную папку и запустить LED_Hub.exe --smoke."""
    with tempfile.TemporaryDirectory(prefix="ledhub-verify-") as tmp_dir:
        tmp = Path(tmp_dir)
        with _open_zip(app_zip) as archive:
            archive.extractall(tmp)
        exe = tmp / "LED_Hub" / "LED_Hub.exe"
        if not exe.is_file():
            raise ReleaseVerifyError(
                f"{app_zip.name}: после распаковки нет LED_Hub/LED_Hub.exe"
            )
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        try:
            result = subprocess.run(
                [str(exe), "--smoke"],
                cwd=str(tmp),
                timeout=_SMOKE_TIMEOUT,
                env=env,
                capture_output=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise ReleaseVerifyError(
                f"Smoke-тест превысил таймаут {_SMOKE_TIMEOUT} c: "
                f"{_clip(_decode(exc.stdout))}"
            ) from exc
        if result.returncode != 0:
            raise ReleaseVerifyError(
                f"Smoke-тест завершился с кодом {result.returncode}.\n"
                f"stdout: {_clip(_decode(result.stdout))}\n"
                f"stderr: {_clip(_decode(result.stderr))}"
            )


def verify_manifest(manifest_path: Path, smoke: bool = True) -> dict:
    """Проверить манифест и все ассеты; вернуть краткий отчёт."""
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ReleaseVerifyError("Манифест: ожидался JSON-объект")
    version = manifest.get("version")
    assets = manifest.get("assets")
    if not isinstance(version, str) or not version:
        raise ReleaseVerifyError("Манифест: отсутствует или пустой version")
    if not isinstance(assets, dict):
        raise ReleaseVerifyError("Манифест: поле assets должно быть словарём")

    base_dir = manifest_path.resolve().parent
    app_name = f"ledhub-{version}-windows-x64.zip"
    model_name = f"{_MODEL_NAME}.zip"
    gateway_name = f"ledhub-{version}-gateway.zip"
    node_name = f"ledhub-{version}-node.zip"
    allinone_name = f"ledhub-{version}-allinone.zip"

    for name in (app_name, model_name, gateway_name, node_name, allinone_name):
        if name not in assets:
            raise ReleaseVerifyError(f"В манифесте нет ассета {name}")
        _verify_asset_file(base_dir / name, assets[name])

    _check_app_zip(base_dir / app_name)
    _check_model_zip(base_dir / model_name)
    _check_firmware_zip(base_dir / gateway_name)
    _check_firmware_zip(base_dir / node_name)
    _check_firmware_zip(base_dir / allinone_name)

    if smoke:
        _run_smoke(base_dir / app_name)

    return {"version": version, "assets": sorted(assets), "smoke": bool(smoke)}


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Проверка релизных ассетов LED Hub по release_manifest.json."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", help="Путь к release_manifest.json.")
    source.add_argument(
        "--dir", help="Каталог с ассетами и release_manifest.json (требует --version)."
    )
    parser.add_argument("--version", help="Версия релиза (обязательна вместе с --dir).")
    parser.add_argument(
        "--no-smoke", action="store_true", help="Пропустить запуск LED_Hub.exe --smoke."
    )
    args = parser.parse_args(argv)

    try:
        if args.manifest:
            manifest_path = Path(args.manifest)
        else:
            if not args.version:
                raise ReleaseVerifyError("Для --dir требуется --version")
            manifest_path = Path(args.dir) / "release_manifest.json"
        result = verify_manifest(manifest_path, smoke=not args.no_smoke)
    except (ReleaseVerifyError, OSError, json.JSONDecodeError) as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1

    print(
        f"OK: checked {len(result['assets'])} assets, "
        f"version {result['version']}, smoke={result['smoke']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
