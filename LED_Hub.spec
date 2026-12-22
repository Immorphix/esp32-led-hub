# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for the Qt/PySide6 LED Hub (python -m ledhub).
# Build:  python -m PyInstaller --noconfirm --clean LED_Hub.spec
#
# The Vosk model "vosk-model-small-ru-0.22" is NOT bundled: keep it next to
# LED_Hub.exe or set LEDHUB_VOSK_MODEL. Vosk runtime DLLs ARE collected.

import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

vosk_datas, vosk_binaries, vosk_hiddenimports = collect_all("vosk")

_version_source = (Path(SPECPATH) / "firmware" / "src" / "config.h").read_text(encoding="utf-8")
_version_match = re.search(r'#define\s+FW_VERSION\s+"([^"]+)"', _version_source)
APP_VERSION = _version_match.group(1) if _version_match else "0.0.0"
_version_parts = [int(part) for part in re.findall(r"\d+", APP_VERSION)[:4]]
while len(_version_parts) < 4:
    _version_parts.append(0)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=tuple(_version_parts),
        prodvers=tuple(_version_parts),
    ),
    kids=[
        StringFileInfo([
            StringTable("040904B0", [
                StringStruct("CompanyName", "Immorphix"),
                StringStruct("FileDescription", "LED Hub"),
                StringStruct("FileVersion", APP_VERSION),
                StringStruct("InternalName", "LED_Hub"),
                StringStruct("LegalCopyright", "Immorphix"),
                StringStruct("OriginalFilename", "LED_Hub.exe"),
                StringStruct("ProductName", "LED Hub"),
                StringStruct("ProductVersion", APP_VERSION),
            ]),
        ]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

hiddenimports = vosk_hiddenimports + collect_submodules("pyaudio") + [
    "serial",
    "serial.tools.list_ports",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
]

a = Analysis(
    ["run_ledhub.py"],
    pathex=[],
    binaries=vosk_binaries,
    datas=vosk_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LED_Hub",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=version_info,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LED_Hub",
)