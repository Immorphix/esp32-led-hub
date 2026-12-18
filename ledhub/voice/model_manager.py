"""Менеджер модели Vosk: скачивание и поиск без хранения в репозитории.

Модель (~40 МБ) не коммитится в git: по умолчанию она кладётся в
пользовательский кэш (LOCALAPPDATA\\LEDHub\\models или ~/.local/share/...),
каталог можно переопределить через LEDHUB_MODELS_DIR. Скачивание идёт с
официального сайта alphacephei.com, при необходимости — из зеркала.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath

DEFAULT_MODEL_NAME = "vosk-model-small-ru-0.22"
OFFICIAL_MODELS_PAGE = "https://alphacephei.com/vosk/models"
OFFICIAL_MODEL_URL_TEMPLATE = "https://alphacephei.com/vosk/models/{name}.zip"
MIRROR_URLS = {
    "vosk-model-small-ru-0.22": "https://github.com/Immorphix/esp32-led-hub/releases/latest/download/vosk-model-small-ru-0.22.zip",
}

_CHUNK_SIZE = 64 * 1024


class ModelDownloadError(RuntimeError):
    """Не удалось скачать или распаковать модель Vosk."""


def models_root() -> Path:
    """Каталог моделей: LEDHUB_MODELS_DIR, иначе LocalAppData, иначе ~/.local/share."""
    env_value = os.environ.get("LEDHUB_MODELS_DIR")
    if env_value:
        return Path(env_value).expanduser()
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        return Path(local_appdata) / "LEDHub" / "models"
    return Path.home() / ".local" / "share" / "LEDHub" / "models"


def model_dir(name: str = DEFAULT_MODEL_NAME) -> Path:
    """Каталог конкретной модели в пользовательском кэше."""
    return models_root() / name


def is_model_installed(path: str | Path) -> bool:
    """Модель считается установленной, если есть каталоги am/ и conf/."""
    p = Path(path)
    return p.is_dir() and (p / "conf").is_dir() and (p / "am").is_dir()


def download_urls(name: str = DEFAULT_MODEL_NAME) -> tuple[str, ...]:
    """Источники скачивания: зеркало (если есть) и официальный сайт."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        raise ValueError(f"Некорректное имя модели: {name!r}")
    official = OFFICIAL_MODEL_URL_TEMPLATE.format(name=name)
    mirror = MIRROR_URLS.get(name)
    return (mirror, official) if mirror else (official,)


def _download_to(url: str, archive_path: Path, progress: Callable[[int, int], None] | None, timeout: float) -> None:
    """Скачивает url в archive_path блоками по 64 КБ с callbacks прогресса."""
    with urllib.request.urlopen(url, timeout=timeout) as response:
        try:
            total = int(response.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            total = 0
        downloaded = 0
        with open(archive_path, "wb") as out_file:
            while True:
                chunk = response.read(_CHUNK_SIZE)
                if not chunk:
                    break
                out_file.write(chunk)
                downloaded += len(chunk)
                if progress is not None:
                    progress(downloaded, total)


def _check_zip_names(names: Sequence[str]) -> None:
    """Все имена архива безопасны и имеют общий корневой каталог."""
    roots: set[str] = set()
    for member in names:
        normalized = member.replace("\\", "/")
        pure = PurePosixPath(normalized)
        if pure.is_absolute() or ".." in pure.parts or re.match(r"^[A-Za-z]:", normalized):
            raise ValueError(f"Небезопасный путь в архиве: {member!r}")
        if pure.parts:
            roots.add(pure.parts[0])
    if not names or len(roots) != 1:
        raise ValueError("Архив не содержит единого корневого каталога модели")


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    """True, если запись zip помечена как символическая ссылка (Unix mode)."""
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def _extract_model(archive_path: Path, extract_dir: Path, name: str) -> Path:
    """Распаковывает архив и возвращает каталог с моделью Vosk."""
    with zipfile.ZipFile(archive_path) as archive:
        infos = archive.infolist()
        _check_zip_names([info.filename for info in infos])
        for info in infos:
            if _is_zip_symlink(info):
                raise ValueError(f"Символическая ссылка в архиве: {info.filename!r}")
        extract_dir.mkdir(parents=True, exist_ok=True)
        root = extract_dir.resolve()
        for info in infos:
            target = (extract_dir / info.filename).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"Небезопасный путь в архиве: {info.filename!r}")
            archive.extract(info, extract_dir)
        for path in extract_dir.rglob("*"):
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError(f"Небезопасный путь в архиве: {path.name!r}")

    entries = [entry for entry in extract_dir.iterdir()]
    nested = extract_dir / name
    if len(entries) == 1 and entries[0].is_dir() and entries[0].name == name and is_model_installed(nested):
        return nested
    if is_model_installed(extract_dir):
        return extract_dir
    raise ValueError("В архиве не найдена структура модели Vosk (каталоги am/ и conf/)")


def download_model(
    name: str = DEFAULT_MODEL_NAME,
    dest_root: str | Path | None = None,
    urls: Sequence[str] | None = None,
    progress: Callable[[int, int], None] | None = None,
    timeout: float = 30.0,
) -> Path:
    """Скачивает и устанавливает модель; возвращает путь к её каталогу."""
    root = Path(dest_root).expanduser() if dest_root else models_root()
    target = root / name
    if is_model_installed(target):
        return target

    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".vosk-dl-", dir=root))
    errors: list[str] = []
    try:
        for url in urls or download_urls(name):
            archive_path = staging / "archive.zip"
            extract_dir = staging / "extract"
            try:
                _download_to(url, archive_path, progress, timeout)
                found = _extract_model(archive_path, extract_dir, name)
                if target.exists():
                    shutil.rmtree(target, ignore_errors=True)
                shutil.move(str(found), str(target))
            except Exception as exc:  # noqa: BLE001 - сеть/архив могут выдать что угодно
                errors.append(f"{url}: {exc}")
                try:
                    archive_path.unlink(missing_ok=True)
                except OSError:
                    pass
                shutil.rmtree(extract_dir, ignore_errors=True)
                continue
            return target
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    reasons = "\n".join(f"  - {reason}" for reason in errors)
    raise ModelDownloadError(
        f"Не удалось скачать модель «{name}».\n"
        f"Причины:\n{reasons}\n"
        f"Скачайте модель вручную со страницы {OFFICIAL_MODELS_PAGE} "
        f"и распакуйте в {root}, либо повторите попытку позже."
    )


def ensure_model(name: str = DEFAULT_MODEL_NAME, **kwargs) -> Path:
    """Возвращает путь к модели; при отсутствии скачивает её."""
    path = model_dir(name)
    if is_model_installed(path):
        return path
    return download_model(name, **kwargs)


def _cli_progress(downloaded: int, total: int) -> None:
    if total > 0:
        percent = downloaded * 100 // total
        print(f"\rСкачано {downloaded / 1e6:.1f} МБ из {total / 1e6:.1f} МБ ({percent}%)", end="", flush=True)
    else:
        print(f"\rСкачано {downloaded / 1e6:.1f} МБ", end="", flush=True)


if __name__ == "__main__":
    try:
        model_path = download_model(DEFAULT_MODEL_NAME, progress=_cli_progress)
    except ModelDownloadError as exc:
        print(file=sys.stderr)
        print(f"Ошибка: {exc}", file=sys.stderr)
        raise SystemExit(1)
    print()
    print(model_path)