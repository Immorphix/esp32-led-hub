"""Тесты палитры: значения совпадают с исходной Tk-темой."""

from ledhub.ui import theme


def test_palette_matches_old_tk_colors():
    assert theme.BG == "#1e1e1e"
    assert theme.BG_ALT == "#2d2d2d"
    assert theme.FG == "#ffffff"
    assert theme.MUTED == "#aaaaaa"
    assert theme.DIM == "#888888"
    assert theme.BORDER == "#555555"
    assert theme.OK == "#00ff00"
    assert theme.WARN == "#ffaa00"
    assert theme.INFO == "#00aaff"
    assert theme.ERROR == "#ff0000"


def test_to_hex():
    assert theme.to_hex((255, 190, 110)) == "#ffbe6e"
    assert theme.to_hex((0, 0, 0)) == "#000000"


def test_contrast_text():
    assert theme.contrast_text((0, 0, 0)) == "#ffffff"
    assert theme.contrast_text((255, 255, 255)) == "#000000"


def test_presets_cover_voice_colors():
    names = [name for name, _ in theme.PRESETS]
    assert len(names) == len(set(names)) == 9
    assert ("Белый", (255, 255, 255)) in theme.PRESETS
