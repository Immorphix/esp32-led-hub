# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for LED_Hub.
# Build with:  pyinstaller --noconfirm --clean LED_Hub.spec
#
# NOTE: the vosk model "vosk-model-small-ru-0.22" is intentionally NOT bundled.
# Place the model folder next to the built exe (dist\LED_Hub\) before running,
# or point VOSK_MODEL_PATH / config at its location.

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = [
    # vosk: C-extension + data files loaded dynamically
    'vosk',
    # pyaudio: _portaudio extension module
    'pyaudio',
    # tray icon
    'pystray',
    # PIL (ImageDraw used for generated icons)
    'PIL',
    'PIL.Image',
    'PIL.ImageDraw',
    # hotkeys / serial devices
    'keyboard',
    'serial',
    'serial.tools.list_ports',
]

# Make sure all vosk submodules are present (ctypes bindings etc.)
hiddenimports += collect_submodules('vosk')

a = Analysis(
    ['led_hub.py'],
    pathex=[],
    binaries=[],
    datas=[],  # no extra data files; model is shipped separately next to the exe
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LED_Hub',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # windowed: no console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='LED_Hub',
)
