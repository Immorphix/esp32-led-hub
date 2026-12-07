"""QSS из палитры ui/theme.py: Qt-версия выглядит как старый Tk."""

from __future__ import annotations

from .. import theme


def build_qss() -> str:
    return f"""
    QWidget {{
        background: {theme.BG};
        color: {theme.FG};
        font-family: "Segoe UI", sans-serif;
        font-size: 10pt;
    }}
    QTabWidget::pane {{
        border: 1px solid {theme.BORDER};
        background: {theme.BG};
    }}
    QTabBar::tab {{
        background: {theme.BG_ALT};
        color: {theme.MUTED};
        padding: 6px 14px;
        border: 1px solid {theme.BORDER};
        border-bottom: none;
    }}
    QTabBar::tab:selected {{
        background: {theme.BG};
        color: {theme.FG};
    }}
    QGroupBox {{
        border: 1px solid {theme.BORDER};
        border-radius: 6px;
        margin-top: 10px;
        padding: 10px 8px 8px 8px;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 10px;
        padding: 0 4px;
        color: {theme.MUTED};
    }}
    QPushButton {{
        background: #3a3a3a;
        border: 1px solid {theme.BORDER};
        border-radius: 4px;
        padding: 5px 10px;
    }}
    QPushButton:hover {{ background: #484848; }}
    QPushButton:pressed {{ background: #2a2a2a; }}
    QPushButton:disabled {{ color: {theme.DIM}; background: #303030; }}
    QLineEdit, QComboBox, QSpinBox, QTextEdit {{
        background: {theme.BG_ALT};
        border: 1px solid {theme.BORDER};
        border-radius: 4px;
        padding: 3px;
    }}
    QSlider::groove:horizontal {{
        height: 6px;
        background: #444444;
        border-radius: 3px;
    }}
    QSlider::handle:horizontal {{
        width: 14px;
        margin: -5px 0;
        background: {theme.INFO};
        border-radius: 7px;
    }}
    QLabel#muted {{ color: {theme.MUTED}; }}
    QLabel#online {{ color: {theme.OK}; }}
    QLabel#offline {{ color: {theme.ERROR}; }}
    QLabel#warn {{ color: {theme.WARN}; }}
    QTextEdit#log {{
        color: {theme.MUTED};
        font-family: Consolas, monospace;
        font-size: 9pt;
    }}
    QCheckBox::indicator, QRadioButton::indicator {{
        width: 14px;
        height: 14px;
    }}
    """
