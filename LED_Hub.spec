# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for the Qt/PySide6 LED Hub (python -m ledhub).
# Build:  python -m PyInstaller --noconfirm --clean LED_Hub.spec
#
# The Vosk model "vosk-model-small-ru-0.22" is NOT bundled: keep it next to
# LED_Hub.exe or set LEDHUB_VOSK_MODEL. Vosk runtime DLLs ARE collected.

from PyInstaller.utils.hooks import collect_all, collect_submodules

vosk_datas, vosk_binaries, vosk_hiddenimports = collect_all("vosk")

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