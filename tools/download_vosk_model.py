#!/usr/bin/env python3
"""Скачивание модели Vosk в пользовательский каталог (модель не хранится в git).

Пример:
    python tools/download_vosk_model.py
    python tools/download_vosk_model.py --model vosk-model-ru-0.42
    python tools/download_vosk_model.py --dir D:\\models
    python tools/download_vosk_model.py --print-urls
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledhub.voice.model_manager import (  # noqa: E402
    DEFAULT_MODEL_NAME,
    OFFICIAL_MODELS_PAGE,
    ModelDownloadError,
    download_model,
    download_urls,
)


def _print_progress(downloaded: int, total: int) -> None:
    if total > 0:
        percent = downloaded * 100 // total
        print(
            f"\rСкачано {downloaded / 1e6:.1f} МБ из {total / 1e6:.1f} МБ ({percent}%)",
            end="",
            flush=True,
        )
    else:
        print(f"\rСкачано {downloaded / 1e6:.1f} МБ", end="", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Скачивает модель Vosk и устанавливает её в пользовательский каталог."
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL_NAME,
        help=f"Имя модели (по умолчанию {DEFAULT_MODEL_NAME}).",
    )
    parser.add_argument(
        "--dir",
        default=None,
        help="Каталог для моделей (по умолчанию пользовательский кэш LEDHub).",
    )
    parser.add_argument(
        "--print-urls",
        action="store_true",
        help="Напечатать источники скачивания и выйти.",
    )
    args = parser.parse_args(argv)

    try:
        urls = download_urls(args.model)
    except ValueError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1

    if args.print_urls:
        print(f"Официальный список моделей: {OFFICIAL_MODELS_PAGE}")
        for url in urls:
            print(url)
        return 0

    print(f"Скачиваю модель «{args.model}»…")
    try:
        path = download_model(args.model, dest_root=args.dir, progress=_print_progress)
    except (ModelDownloadError, ValueError) as exc:
        print(file=sys.stderr)
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    print()
    print(f"Модель готова: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())