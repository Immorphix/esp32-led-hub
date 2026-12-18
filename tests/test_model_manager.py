"""Тесты менеджера модели Vosk, поиска модели и пути конфига.

Сеть не используется: urllib.request.urlopen подменяется фейковым ответом
со stream-чтением zip-архива из памяти, файлы создаются в tmp_path.
"""

from __future__ import annotations

import io
import os
import stat
import subprocess
import sys
import urllib.error
import zipfile
from pathlib import Path

import pytest

from ledhub import config
from ledhub.voice import model_manager, recognition
from ledhub.voice.model_manager import (
    DEFAULT_MODEL_NAME,
    MIRROR_URLS,
    OFFICIAL_MODEL_URL_TEMPLATE,
    ModelDownloadError,
    download_model,
    download_urls,
    ensure_model,
    is_model_installed,
    model_dir,
    models_root,
)


# ---------- вспомогательные данные ----------


def make_model(path: Path, *, am: bool = True, conf: bool = True) -> Path:
    """Создаёт каталог, похожий на модель Vosk."""
    path.mkdir(parents=True, exist_ok=True)
    if am:
        (path / "am").mkdir(exist_ok=True)
        (path / "am" / "final.mdl").write_bytes(b"model")
    if conf:
        (path / "conf").mkdir(exist_ok=True)
        (path / "conf" / "mfcc.conf").write_text("--sample-frequency=16000", encoding="utf-8")
    return path


def make_zip(
    name: str = DEFAULT_MODEL_NAME,
    *,
    root: bool = True,
    am: bool = True,
    conf: bool = True,
    payload: bytes = b"readme",
    extra_names: tuple[str, ...] = (),
) -> bytes:
    """Собирает zip в памяти; ZIP_STORED сохраняет размер payload."""
    buffer = io.BytesIO()
    prefix = f"{name}/" if root else ""
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        if am:
            archive.writestr(prefix + "am/final.mdl", b"model")
        if conf:
            archive.writestr(prefix + "conf/mfcc.conf", b"--sample-frequency=16000")
        archive.writestr(prefix + "README", payload)
        for extra in extra_names:
            archive.writestr(extra, b"evil")
    return buffer.getvalue()


class FakeResponse:
    """Минимальный ответ urlopen: заголовки + потоковое чтение."""

    def __init__(self, payload: bytes) -> None:
        self._buffer = io.BytesIO(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def read(self, size: int = -1) -> bytes:
        return self._buffer.read(size)

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc_info) -> bool:
        return False


def opener_for(payload: bytes, calls: list[str] | None = None):
    def opener(url: str, timeout: float | None = None) -> FakeResponse:
        if calls is not None:
            calls.append(url)
        return FakeResponse(payload)

    return opener


def opener_from_map(mapping: dict[str, object], calls: list[str]):
    def opener(url: str, timeout: float | None = None) -> FakeResponse:
        calls.append(url)
        value = mapping[url]
        if isinstance(value, Exception):
            raise value
        assert isinstance(value, bytes)
        return FakeResponse(value)

    return opener


# ---------- 1. models_root / model_dir ----------


def test_models_root_env_has_priority(tmp_path, monkeypatch):
    custom = tmp_path / "custom-models"
    monkeypatch.setenv("LEDHUB_MODELS_DIR", str(custom))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))

    assert models_root() == custom
    assert model_dir("some-model") == custom / "some-model"


def test_models_root_uses_localappdata(tmp_path, monkeypatch):
    monkeypatch.delenv("LEDHUB_MODELS_DIR", raising=False)
    appdata = tmp_path / "appdata"
    monkeypatch.setenv("LOCALAPPDATA", str(appdata))

    root = models_root()

    assert root == appdata / "LEDHub" / "models"
    assert model_dir() == root / DEFAULT_MODEL_NAME


def test_models_root_falls_back_to_home(tmp_path, monkeypatch):
    monkeypatch.delenv("LEDHUB_MODELS_DIR", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))

    assert models_root() == home / ".local" / "share" / "LEDHub" / "models"


# ---------- 2. is_model_installed ----------


def test_is_model_installed_requires_am_and_conf(tmp_path):
    assert is_model_installed(make_model(tmp_path / "full")) is True
    assert is_model_installed(make_model(tmp_path / "only-am", conf=False)) is False
    assert is_model_installed(make_model(tmp_path / "only-conf", am=False)) is False
    assert is_model_installed(tmp_path / "missing") is False

    plain_file = tmp_path / "file"
    plain_file.write_text("x", encoding="utf-8")
    assert is_model_installed(plain_file) is False


# ---------- 3. download_urls ----------


def test_download_urls_default_prefers_mirror_then_official():
    urls = download_urls()

    assert len(urls) == 2
    assert urls[0] == MIRROR_URLS[DEFAULT_MODEL_NAME]
    assert "github.com" in urls[0]
    assert urls[1] == OFFICIAL_MODEL_URL_TEMPLATE.format(name=DEFAULT_MODEL_NAME)
    assert urls[1] == "https://alphacephei.com/vosk/models/vosk-model-small-ru-0.22.zip"


def test_download_urls_other_model_only_official():
    urls = download_urls("vosk-model-ru-0.42")

    assert urls == ("https://alphacephei.com/vosk/models/vosk-model-ru-0.42.zip",)


@pytest.mark.parametrize("name", ["", " ", "../x", "a/b", "a b", "a\\b", "/abs"])
def test_download_urls_rejects_unsafe_names(name):
    with pytest.raises(ValueError):
        download_urls(name)


# ---------- 4. download_model: успешное скачивание ----------


def test_download_model_streams_zip_reports_progress_and_installs(tmp_path, monkeypatch):
    dest = tmp_path / "models"
    payload = make_zip(payload=os.urandom(200_000))
    calls: list[str] = []
    progress: list[tuple[int, int]] = []
    monkeypatch.setattr(
        model_manager.urllib.request,
        "urlopen",
        opener_for(payload, calls),
    )

    result = download_model(dest_root=dest, progress=lambda done, total: progress.append((done, total)))

    assert result == dest / DEFAULT_MODEL_NAME
    assert is_model_installed(result) is True
    assert (result / "am" / "final.mdl").is_file()
    assert (result / "conf" / "mfcc.conf").is_file()
    assert (result / "README").is_file()
    assert calls == [download_urls()[0]]
    assert [entry.name for entry in dest.iterdir()] == [DEFAULT_MODEL_NAME]

    # Архив больше одного чанка: done строго растёт и доходит до total.
    assert len(progress) >= 2
    dones = [done for done, _total in progress]
    totals = {total for _done, total in progress}
    assert dones == sorted(dones)
    assert len(set(dones)) == len(dones)
    assert totals == {len(payload)}
    assert progress[-1][0] == len(payload)


def test_download_model_skips_network_when_already_installed(tmp_path, monkeypatch):
    dest = tmp_path / "models"
    installed = make_model(dest / DEFAULT_MODEL_NAME)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("сеть не должна вызываться для установленной модели")

    monkeypatch.setattr(model_manager.urllib.request, "urlopen", forbidden)

    assert download_model(dest_root=dest) == installed


# ---------- 5. fallback по URL ----------


def test_download_model_falls_back_to_second_url(tmp_path, monkeypatch):
    dest = tmp_path / "models"
    good = "https://good.example/model.zip"
    bad = "https://bad.example/model.zip"
    payload = make_zip()
    calls: list[str] = []
    progress: list[tuple[int, int]] = []
    mapping = {
        bad: urllib.error.HTTPError(bad, 404, "Not Found", {}, None),
        good: payload,
    }
    monkeypatch.setattr(
        model_manager.urllib.request,
        "urlopen",
        opener_from_map(mapping, calls),
    )

    result = download_model(
        dest_root=dest,
        urls=(bad, good),
        progress=lambda done, total: progress.append((done, total)),
    )

    assert result == dest / DEFAULT_MODEL_NAME
    assert is_model_installed(result) is True
    assert calls == [bad, good]
    assert progress and progress[-1][0] == len(payload)
    assert [entry.name for entry in dest.iterdir()] == [DEFAULT_MODEL_NAME]


def test_download_model_all_urls_fail_cleans_staging(tmp_path, monkeypatch):
    dest = tmp_path / "models"
    first = "https://first.example/model.zip"
    second = "https://second.example/model.zip"
    calls: list[str] = []
    mapping = {
        first: urllib.error.URLError("connection refused"),
        second: urllib.error.HTTPError(second, 503, "Unavailable", {}, None),
    }
    monkeypatch.setattr(
        model_manager.urllib.request,
        "urlopen",
        opener_from_map(mapping, calls),
    )

    with pytest.raises(ModelDownloadError) as excinfo:
        download_model(name="vosk-model-ru-0.42", dest_root=dest, urls=(first, second))

    message = str(excinfo.value)
    assert "vosk-model-ru-0.42" in message
    assert first in message
    assert second in message
    assert calls == [first, second]
    assert dest.is_dir()
    assert not (dest / "vosk-model-ru-0.42").exists()
    assert list(dest.glob(".vosk-dl-*")) == []


# ---------- 6. безопасность zip ----------


@pytest.mark.parametrize(
    "payload",
    [
        make_zip(extra_names=("../evil.txt",)),
        make_zip(extra_names=("/absolute-evil.txt",)),
        make_zip(root=False),
        make_zip(am=False, conf=False),
    ],
    ids=["parent-dir", "absolute", "no-single-root", "no-am-conf"],
)
def test_download_model_rejects_unsafe_or_incomplete_zip(tmp_path, monkeypatch, payload):
    dest = tmp_path / "models"
    url = "https://only.example/model.zip"
    monkeypatch.setattr(
        model_manager.urllib.request,
        "urlopen",
        opener_for(payload),
    )

    with pytest.raises(ModelDownloadError) as excinfo:
        download_model(dest_root=dest, urls=(url,))

    assert url in str(excinfo.value)
    assert not (dest / DEFAULT_MODEL_NAME).exists()
    assert list(dest.glob(".vosk-dl-*")) == []
    assert not (tmp_path / "evil.txt").exists()
    assert not (dest / "evil.txt").exists()


def test_download_model_rejects_zip_with_symlink(tmp_path, monkeypatch):
    dest = tmp_path / "models"
    url = "https://only.example/model.zip"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr(f"{DEFAULT_MODEL_NAME}/am/final.mdl", b"model")
        archive.writestr(f"{DEFAULT_MODEL_NAME}/conf/mfcc.conf", b"--sample-frequency=16000")
        info = zipfile.ZipInfo(f"{DEFAULT_MODEL_NAME}/evil-link")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "/etc/passwd")
    payload = buffer.getvalue()
    monkeypatch.setattr(model_manager.urllib.request, "urlopen", opener_for(payload))

    with pytest.raises(ModelDownloadError) as excinfo:
        download_model(dest_root=dest, urls=(url,))

    assert url in str(excinfo.value)
    assert not (dest / DEFAULT_MODEL_NAME).exists()
    assert list(dest.glob(".vosk-dl-*")) == []
    assert not (dest / DEFAULT_MODEL_NAME / "evil-link").exists()


# ---------- 7. ensure_model ----------


def test_ensure_model_returns_installed_without_download(tmp_path, monkeypatch):
    root = tmp_path / "models"
    installed = make_model(root / DEFAULT_MODEL_NAME)
    monkeypatch.setenv("LEDHUB_MODELS_DIR", str(root))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("download_model не должен вызываться")

    monkeypatch.setattr(model_manager, "download_model", forbidden)

    assert ensure_model() == installed


def test_ensure_model_downloads_when_missing(tmp_path, monkeypatch):
    root = tmp_path / "empty"
    monkeypatch.setenv("LEDHUB_MODELS_DIR", str(root))
    sentinel = tmp_path / "downloaded-model"
    calls: list[tuple] = []

    def fake_download(name=DEFAULT_MODEL_NAME, **kwargs):
        calls.append((name, kwargs))
        return sentinel

    monkeypatch.setattr(model_manager, "download_model", fake_download)

    assert ensure_model("vosk-model-ru-0.42") == sentinel
    assert calls == [("vosk-model-ru-0.42", {})]


# ---------- 8. recognition.model_candidates / find_model_path ----------


@pytest.fixture
def isolated_model_env(tmp_path, monkeypatch):
    monkeypatch.delenv("LEDHUB_VOSK_MODEL", raising=False)
    monkeypatch.delenv("LED_HUB_VOSK_MODEL", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    root = tmp_path / "models"
    root.mkdir()
    monkeypatch.setenv("LEDHUB_MODELS_DIR", str(root))
    return root


def test_find_model_path_finds_default_in_models_root(isolated_model_env):
    installed = make_model(isolated_model_env / DEFAULT_MODEL_NAME)

    candidates = [str(path) for path in recognition.model_candidates()]

    assert candidates[0] == str(isolated_model_env / DEFAULT_MODEL_NAME)
    assert recognition.find_model_path() == installed


def test_find_model_path_falls_back_to_other_installed_model(isolated_model_env):
    other = make_model(isolated_model_env / "vosk-model-ru-0.42")

    candidates = recognition.model_candidates()

    assert other in candidates
    assert isolated_model_env / DEFAULT_MODEL_NAME not in candidates or not (
        isolated_model_env / DEFAULT_MODEL_NAME
    ).is_dir()
    assert recognition.find_model_path() == other


def test_find_model_path_ignores_folder_without_am_conf(isolated_model_env):
    broken = isolated_model_env / "vosk-model-broken"
    (broken / "conf").mkdir(parents=True)

    candidates = recognition.model_candidates()

    assert broken not in candidates
    assert recognition.find_model_path() is None


def test_model_candidates_explicit_and_env_priority(isolated_model_env, tmp_path, monkeypatch):
    default = make_model(isolated_model_env / DEFAULT_MODEL_NAME)
    explicit = tmp_path / "explicit-model"
    explicit.mkdir()
    env_model = tmp_path / "env-model"
    env_model.mkdir()

    candidates = recognition.model_candidates(explicit)
    assert candidates[0] == explicit
    assert recognition.find_model_path(explicit) == explicit

    monkeypatch.setenv("LEDHUB_VOSK_MODEL", str(env_model))
    assert recognition.find_model_path() == env_model
    assert recognition.find_model_path() != default


def test_model_candidates_are_unique(isolated_model_env):
    make_model(isolated_model_env / DEFAULT_MODEL_NAME)

    paths = [str(path) for path in recognition.model_candidates()]

    assert len(paths) == len(set(paths))


# ---------- 9. config.default_config_path ----------


def test_default_config_path_not_frozen():
    assert getattr(sys, "frozen", False) is False
    assert config.default_config_path() == Path(config.CONFIG_FILE)


def test_default_config_path_frozen_uses_existing_near_exe(tmp_path, monkeypatch):
    exe_dir = tmp_path / "dist"
    exe_dir.mkdir()
    existing = exe_dir / config.CONFIG_FILE
    existing.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "ledhub.exe"))

    assert config.default_config_path() == existing


def test_default_config_path_frozen_writable_exe_dir(tmp_path, monkeypatch):
    exe_dir = tmp_path / "dist"
    exe_dir.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "ledhub.exe"))

    path = config.default_config_path()

    assert path == exe_dir / config.CONFIG_FILE
    assert list(exe_dir.glob(".ledhub_write_test_*")) == []


def test_default_config_path_frozen_unwritable_uses_localappdata(tmp_path, monkeypatch):
    exe_dir = tmp_path / "readonly"
    exe_dir.mkdir()
    appdata = tmp_path / "localappdata"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "ledhub.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(appdata))

    def deny_write(self, *_args, **_kwargs):
        raise OSError("access denied")

    monkeypatch.setattr(Path, "write_text", deny_write)

    path = config.default_config_path()

    assert path == appdata / "LEDHub" / config.CONFIG_FILE
    assert path.parent.is_dir()


# ---------- 10. CLI tools/download_vosk_model.py ----------


def _run_tool(*args: str) -> subprocess.CompletedProcess:
    repo_root = Path(__file__).resolve().parents[1]
    script = repo_root / "tools" / "download_vosk_model.py"
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_cli_print_urls_exits_zero_without_network():
    result = _run_tool("--print-urls")

    assert result.returncode == 0, result.stderr
    assert MIRROR_URLS[DEFAULT_MODEL_NAME] in result.stdout
    assert OFFICIAL_MODEL_URL_TEMPLATE.format(name=DEFAULT_MODEL_NAME) in result.stdout
    assert "https://alphacephei.com/vosk/models" in result.stdout


def test_cli_help_exits_zero():
    result = _run_tool("--help")

    assert result.returncode == 0
    assert "--print-urls" in result.stdout
    assert "--model" in result.stdout
