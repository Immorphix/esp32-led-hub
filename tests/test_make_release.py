"""Независимые тесты релизного упаковщика tools/make_release.py.

Работают только на временных каталогах (tmp_path): без COM, сети и реальных
сборок. Проверяют состав архивов, манифест, CLI и требования к зависимостям.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import make_release as mr  # noqa: E402


# --------------------------------------------------------------------------
# Вспомогательные фикстуры
# --------------------------------------------------------------------------


@pytest.fixture()
def release_tree(tmp_path: Path) -> dict[str, Path]:
    """Собирает минимальное дерево исходников для релиза во временном каталоге."""
    dist = tmp_path / "dist" / "LED_Hub"
    (dist / "_internal" / "sub").mkdir(parents=True)
    (dist / "_internal" / "qt.dll").write_bytes(b"qt-dll")
    (dist / "_internal" / "sub" / "a.dat").write_bytes(b"data-a")
    (dist / "_internal" / "__pycache__").mkdir()
    (dist / "_internal" / "__pycache__" / "junk.pyc").write_bytes(b"junk")
    (dist / "LED_Hub.exe").write_bytes(b"MZ-exe")
    (dist / "led_hub_config.json").write_text("{}", encoding="utf-8")
    vosk = dist / "vosk-model-small-ru-0.22" / "am"
    vosk.mkdir(parents=True)
    (vosk / "x").write_bytes(b"model-stray")

    packaging = tmp_path / "packaging"
    packaging.mkdir()
    (packaging / "README_START.txt").write_text("start readme", encoding="utf-8")
    (packaging / "README_FLASH.txt").write_text("flash readme", encoding="utf-8")
    (packaging / "THIRD_PARTY_NOTICES.txt").write_text("notices", encoding="utf-8")

    model = tmp_path / "model"
    (model / "am").mkdir(parents=True)
    (model / "conf").mkdir()
    (model / "am" / "a.bin").write_bytes(b"am-bin")
    (model / "conf" / "c.conf").write_bytes(b"conf-data")
    (model / "README").write_text("model readme", encoding="utf-8")

    boot_app0 = tmp_path / "boot_app0.bin"
    boot_app0.write_bytes(b"boot-app0")

    fw = tmp_path / "fw"
    for role in ("gateway", "node", "allinone"):
        role_dir = fw / role
        role_dir.mkdir(parents=True)
        (role_dir / "bootloader.bin").write_bytes(f"bootloader-{role}".encode())
        (role_dir / "partitions.bin").write_bytes(f"partitions-{role}".encode())
        (role_dir / "firmware.bin").write_bytes(f"firmware-{role}".encode())
        (role_dir / "firmware.factory.bin").write_bytes(f"factory-{role}".encode())

    return {
        "dist": dist,
        "packaging": packaging,
        "model": model,
        "fw": fw,
        "boot_app0": boot_app0,
        "out": tmp_path / "out",
        "tmp": tmp_path,
    }


# --------------------------------------------------------------------------
# 1. read_fw_version
# --------------------------------------------------------------------------


def test_read_fw_version():
    version = mr.read_fw_version()
    assert isinstance(version, str)
    assert version
    assert re.fullmatch(r"(?:\d+\.\d+\.\d+|dev)", version), version


# --------------------------------------------------------------------------
# 2. sha256_file
# --------------------------------------------------------------------------


def test_sha256_file(tmp_path: Path):
    payload = b"led hub test payload \x00\x01\x02" * 100
    path = tmp_path / "sample.bin"
    path.write_bytes(payload)
    assert mr.sha256_file(path) == hashlib.sha256(payload).hexdigest()


# --------------------------------------------------------------------------
# 3. build_app_zip
# --------------------------------------------------------------------------


def _names(zip_path: Path) -> set[str]:
    with zipfile.ZipFile(zip_path) as zf:
        return set(zf.namelist())


def test_build_app_zip_contents(release_tree):
    out_zip = release_tree["tmp"] / "app.zip"
    info = mr.build_app_zip(release_tree["dist"], out_zip, release_tree["packaging"])

    assert out_zip.is_file()
    assert info["size"] == out_zip.stat().st_size
    assert info["sha256"] == mr.sha256_file(out_zip)

    names = _names(out_zip)
    assert "LED_Hub/LED_Hub.exe" in names
    assert "LED_Hub/_internal/qt.dll" in names
    assert "LED_Hub/_internal/sub/a.dat" in names
    assert any(n.endswith("README_START.txt") for n in names)
    assert any(n.endswith("THIRD_PARTY_NOTICES.txt") for n in names)
    assert not any("led_hub_config.json" in n for n in names)
    assert not any("vosk-model" in n for n in names)
    assert not any("__pycache__" in n for n in names)


def test_build_app_zip_missing_exe(release_tree):
    dist = release_tree["dist"]
    (dist / "LED_Hub.exe").unlink()
    with pytest.raises(FileNotFoundError):
        mr.build_app_zip(dist, release_tree["tmp"] / "app.zip", release_tree["packaging"])


def test_build_app_zip_missing_internal(release_tree):
    import shutil

    dist = release_tree["dist"]
    shutil.rmtree(dist / "_internal")
    with pytest.raises(FileNotFoundError):
        mr.build_app_zip(dist, release_tree["tmp"] / "app.zip", release_tree["packaging"])


# --------------------------------------------------------------------------
# 4. build_model_zip
# --------------------------------------------------------------------------


def test_build_model_zip_contents(release_tree):
    out_zip = release_tree["tmp"] / f"{mr.MODEL_NAME}.zip"
    info = mr.build_model_zip(release_tree["model"], out_zip, release_tree["packaging"])

    assert out_zip.name == "vosk-model-small-ru-0.22.zip"
    assert info["size"] == out_zip.stat().st_size
    assert info["sha256"] == mr.sha256_file(out_zip)

    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())
        assert names == {
            f"{mr.MODEL_NAME}/am/a.bin",
            f"{mr.MODEL_NAME}/conf/c.conf",
            f"{mr.MODEL_NAME}/README",
            f"{mr.MODEL_NAME}/THIRD_PARTY_NOTICES.txt",
        }
        # Все записи лежат под корнем модели.
        assert all(n.startswith(f"{mr.MODEL_NAME}/") for n in names)
        assert zf.read(f"{mr.MODEL_NAME}/am/a.bin") == b"am-bin"
        assert zf.read(f"{mr.MODEL_NAME}/THIRD_PARTY_NOTICES.txt") == b"notices"


@pytest.mark.parametrize("missing", ["am", "conf"])
def test_build_model_zip_missing_subdirs(release_tree, missing):
    import shutil

    shutil.rmtree(release_tree["model"] / missing)
    with pytest.raises(FileNotFoundError):
        mr.build_model_zip(
            release_tree["model"], release_tree["tmp"] / "model.zip", release_tree["packaging"]
        )


# --------------------------------------------------------------------------
# 5. build_firmware_zip
# --------------------------------------------------------------------------


def test_build_firmware_zip_contents(release_tree):
    env_dir = release_tree["fw"] / "gateway"
    out_zip = release_tree["tmp"] / "gateway.zip"
    info = mr.build_firmware_zip(
        env_dir,
        out_zip,
        release_tree["boot_app0"],
        release_tree["packaging"] / "README_FLASH.txt",
    )

    assert info["size"] == out_zip.stat().st_size
    assert info["sha256"] == mr.sha256_file(out_zip)
    assert info["files"] == 6

    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())
        assert {
            "bootloader.bin",
            "boot_app0.bin",
            "partitions.bin",
            "firmware.bin",
            "firmware.factory.bin",
            "README_FLASH.txt",
        }.issubset(names)
        # Плоский архив: без вложенных каталогов.
        assert all("/" not in n for n in names)
        assert zf.read("bootloader.bin") == b"bootloader-gateway"
        assert zf.read("boot_app0.bin") == b"boot-app0"
        assert zf.read("partitions.bin") == b"partitions-gateway"
        assert zf.read("firmware.bin") == b"firmware-gateway"
        assert zf.read("firmware.factory.bin") == b"factory-gateway"
        assert zf.read("README_FLASH.txt") == b"flash readme"


@pytest.mark.parametrize(
    "missing",
    ["bootloader.bin", "partitions.bin", "firmware.bin", "firmware.factory.bin"],
)
def test_build_firmware_zip_missing_source(release_tree, missing):
    env_dir = release_tree["fw"] / "gateway"
    (env_dir / missing).unlink()
    with pytest.raises(FileNotFoundError):
        mr.build_firmware_zip(
            env_dir,
            release_tree["tmp"] / "gateway.zip",
            release_tree["boot_app0"],
            release_tree["packaging"] / "README_FLASH.txt",
        )


def test_build_firmware_zip_missing_boot_app0(release_tree):
    release_tree["boot_app0"].unlink()
    with pytest.raises(FileNotFoundError):
        mr.build_firmware_zip(
            release_tree["fw"] / "gateway",
            release_tree["tmp"] / "gateway.zip",
            release_tree["boot_app0"],
            release_tree["packaging"] / "README_FLASH.txt",
        )


def test_build_firmware_zip_missing_readme(release_tree):
    (release_tree["packaging"] / "README_FLASH.txt").unlink()
    with pytest.raises(FileNotFoundError):
        mr.build_firmware_zip(
            release_tree["fw"] / "gateway",
            release_tree["tmp"] / "gateway.zip",
            release_tree["boot_app0"],
            release_tree["packaging"] / "README_FLASH.txt",
        )


# --------------------------------------------------------------------------
# 6. make_release + manifest
# --------------------------------------------------------------------------


def _call_make_release(release_tree, version="9.9.9"):
    return mr.make_release(
        version,
        release_tree["out"],
        release_tree["dist"],
        release_tree["fw"],
        release_tree["model"],
        release_tree["boot_app0"],
        release_tree["packaging"],
    )


def test_make_release_assets_and_manifest(release_tree):
    version = "9.9.9"
    manifest = _call_make_release(release_tree, version)
    out = release_tree["out"]

    expected = {
        f"ledhub-{version}-windows-x64.zip",
        "vosk-model-small-ru-0.22.zip",
        f"ledhub-{version}-gateway.zip",
        f"ledhub-{version}-node.zip",
        f"ledhub-{version}-allinone.zip",
    }
    assert set(manifest["assets"]) == expected
    for name in expected:
        assert (out / name).is_file()

    manifest_path = out / "release_manifest.json"
    assert manifest_path.is_file()
    on_disk = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest == on_disk
    assert on_disk["version"] == version
    assert set(on_disk["assets"]) == expected

    for name, info in on_disk["assets"].items():
        asset = out / name
        assert info["size"] == asset.stat().st_size
        assert info["sha256"] == hashlib.sha256(asset.read_bytes()).hexdigest()
        assert info["sha256"] == mr.sha256_file(asset)


def test_make_release_overwrites_without_error(release_tree):
    first = _call_make_release(release_tree, "9.9.9")
    second = _call_make_release(release_tree, "9.9.9")
    assert first["assets"].keys() == second["assets"].keys()
    for name, info in second["assets"].items():
        assert info["size"] == (release_tree["out"] / name).stat().st_size
    assert json.loads((release_tree["out"] / "release_manifest.json").read_text("utf-8")) == second


# --------------------------------------------------------------------------
# 7. CLI main()
# --------------------------------------------------------------------------


def _cli_argv(release_tree, out_dir: Path, version: str = "9.9.9") -> list[str]:
    return [
        "--version",
        version,
        "--out-dir",
        str(out_dir),
        "--dist-dir",
        str(release_tree["dist"]),
        "--firmware-dir",
        str(release_tree["fw"]),
        "--model-dir",
        str(release_tree["model"]),
        "--boot-app0",
        str(release_tree["boot_app0"]),
        "--packaging-dir",
        str(release_tree["packaging"]),
    ]


def test_main_cli_success(release_tree):
    out = release_tree["out"]
    rc = mr.main(_cli_argv(release_tree, out))
    assert rc == 0
    for name in (
        "ledhub-9.9.9-windows-x64.zip",
        "vosk-model-small-ru-0.22.zip",
        "ledhub-9.9.9-gateway.zip",
        "ledhub-9.9.9-node.zip",
        "ledhub-9.9.9-allinone.zip",
        "release_manifest.json",
    ):
        assert (out / name).is_file(), name


def test_main_cli_missing_dist(release_tree, capsys):
    out = release_tree["out"]
    argv = _cli_argv(release_tree, out)
    idx = argv.index("--dist-dir")
    argv[idx + 1] = str(release_tree["tmp"] / "no-such-dist")
    rc = mr.main(argv)
    assert rc == 1
    captured = capsys.readouterr()
    assert "ОШИБКА" in captured.err


# --------------------------------------------------------------------------
# 8. verify_release (если уже существует)
# --------------------------------------------------------------------------

_VERIFY_PATH = ROOT / "tools" / "verify_release.py"
if _VERIFY_PATH.is_file():

    def test_verify_release_ok_and_errors(release_tree):
        from tools import verify_release as vr

        _call_make_release(release_tree, "9.9.9")
        out = release_tree["out"]
        manifest_path = out / "release_manifest.json"
        vr.verify_manifest(manifest_path, smoke=False)

        # 1) Порча ассета (несовпадение sha256).
        gateway = out / "ledhub-9.9.9-gateway.zip"
        original = gateway.read_bytes()
        gateway.write_bytes(original + b"corrupted")
        with pytest.raises(vr.ReleaseVerifyError):
            vr.verify_manifest(manifest_path, smoke=False)
        gateway.write_bytes(original)

        # 2) Удаление ассета.
        gateway.unlink()
        with pytest.raises(vr.ReleaseVerifyError):
            vr.verify_manifest(manifest_path, smoke=False)
        gateway.write_bytes(original)

        # 3) В app zip подложен запрещённый led_hub_config.json.
        app_zip = out / "ledhub-9.9.9-windows-x64.zip"
        tampered = out / "_tampered_app.zip"
        with zipfile.ZipFile(app_zip) as src, zipfile.ZipFile(
            tampered, "w", compression=zipfile.ZIP_DEFLATED
        ) as dst:
            for item in src.infolist():
                dst.writestr(item, src.read(item.filename))
            dst.writestr("LED_Hub/led_hub_config.json", "{}")
        tampered.replace(app_zip)

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        info = manifest["assets"][app_zip.name]
        info["size"] = app_zip.stat().st_size
        info["sha256"] = mr.sha256_file(app_zip)
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        with pytest.raises(vr.ReleaseVerifyError):
            vr.verify_manifest(manifest_path, smoke=False)


# --------------------------------------------------------------------------
# 9. Зависимости и build_exe.bat
# --------------------------------------------------------------------------


def test_requirements_runtime_only():
    lines = [
        line.strip().lower()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    names = {re.split(r"[<>=!~]", line, maxsplit=1)[0].strip() for line in lines}
    assert names == {"pyserial", "pyaudio", "vosk", "pyside6"}
    for forbidden in ("pytest", "pyinstaller"):
        assert forbidden not in names


def test_requirements_dev_and_build_bat():
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").lower()
    assert "pytest" in dev
    assert "pyinstaller" in dev

    bat = (ROOT / "build_exe.bat").read_text(encoding="utf-8", errors="replace")
    assert "requirements-dev.txt" in bat
    assert "--upgrade pyinstaller" not in bat.lower()
