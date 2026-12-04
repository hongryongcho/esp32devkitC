"""Dark theme: palette constants + application style sheet."""
from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtGui, QtWidgets

BG = "#15181e"          # window
SURFACE = "#1d2129"     # cards / groups
SURFACE_2 = "#252a34"   # inputs, raised
BORDER = "#323845"
TEXT = "#e6e9ef"
MUTED = "#8b93a3"
ACCENT = "#4c9aff"
OK = "#2fbf71"
WARN = "#f2a93b"
ERR = "#ef5350"
IDLE = "#5b6270"

FONT_FAMILY = "Malgun Gothic"

QSS = f"""
* {{ font-family: "{FONT_FAMILY}", "Segoe UI"; font-size: 10pt; }}
QMainWindow, QWidget {{ background: {BG}; color: {TEXT}; }}
QToolTip {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QToolBar {{ background: {SURFACE}; border: none; border-bottom: 1px solid {BORDER}; padding: 6px; spacing: 6px; }}
QToolBar QLabel {{ background: transparent; color: {MUTED}; }}
QStatusBar {{ background: {SURFACE}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar QLabel {{ background: transparent; padding: 0 6px; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER}; }}
QTabBar {{ background: {BG}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 10px 22px; border: none;
               border-bottom: 3px solid transparent; font-size: 11pt; font-weight: 600; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 3px solid {ACCENT}; }}

QGroupBox {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px;
            margin-top: 14px; padding: 14px 10px 10px 10px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {MUTED}; }}

QFrame#card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 15pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 11pt; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#kpi {{ font-size: 20pt; font-weight: 700; }}
QLabel#kpiUnit {{ color: {MUTED}; font-size: 10pt; }}

QPushButton {{ background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 6px;
              padding: 6px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: #5d6472; border-color: #2a2f39; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 700; }}
QPushButton#primary:hover {{ background: #6aabff; }}
QPushButton#primary:disabled {{ background: #2c3e5c; color: #7d8aa0; }}
QPushButton#start {{ background: {OK}; border: none; color: white; font-weight: 700; font-size: 11pt;
                    padding: 8px 22px; }}
QPushButton#start:hover {{ background: #3fd683; }}
QPushButton#start:disabled {{ background: #24513a; color: #7fa08d; }}
QPushButton#stop {{ background: {ERR}; border: none; color: white; font-weight: 700; font-size: 11pt;
                   padding: 8px 22px; }}
QPushButton#stop:hover {{ background: #ff6b67; }}
QPushButton#stop:disabled {{ background: #5a2b2b; color: #a07f7f; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 4px 6px; selection-background-color: {ACCENT}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QSpinBox[modified="true"], QComboBox[modified="true"], QLineEdit[modified="true"] {{
    border: 1px solid {WARN}; background: #3a3020; }}
QCheckBox[modified="true"] {{ color: {WARN}; }}
QLineEdit:read-only {{ color: {MUTED}; background: {SURFACE}; }}
QSpinBox[invalid="true"], QComboBox[invalid="true"] {{ border: 1px solid {ERR}; background: #3a2020; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER};
                              selection-background-color: {ACCENT}; }}
QPlainTextEdit {{ background: #101318; }}

QCheckBox {{ spacing: 6px; background: transparent; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER};
                       background: {SURFACE_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QTableWidget, QTableView {{ background: {SURFACE}; alternate-background-color: #20252e;
    gridline-color: {BORDER}; border: 1px solid {BORDER}; border-radius: 8px; }}
QHeaderView::section {{ background: {SURFACE_2}; color: {MUTED}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 5px; font-weight: 600; }}
QTableWidget::item:selected {{ background: #2b3c57; }}

QListWidget#nav {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; padding: 6px;
                  outline: none; }}
QListWidget#nav::item {{ padding: 10px 12px; border-radius: 6px; color: {MUTED}; }}
QListWidget#nav::item:selected {{ background: #243450; color: {TEXT}; }}
QListWidget#nav::item:hover {{ color: {TEXT}; }}

QProgressBar {{ background: {SURFACE_2}; border: none; border-radius: 4px; height: 8px; text-align: center;
               color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QSplitter::handle {{ background: {BG}; }}
"""


def apply(app: QtWidgets.QApplication) -> None:
    app.setStyle("Fusion")
    pal = QtGui.QPalette()
    for role, color in [
        (QtGui.QPalette.Window, BG), (QtGui.QPalette.WindowText, TEXT),
        (QtGui.QPalette.Base, SURFACE_2), (QtGui.QPalette.AlternateBase, SURFACE),
        (QtGui.QPalette.Text, TEXT), (QtGui.QPalette.Button, SURFACE_2),
        (QtGui.QPalette.ButtonText, TEXT), (QtGui.QPalette.Highlight, ACCENT),
        (QtGui.QPalette.HighlightedText, "#ffffff"), (QtGui.QPalette.ToolTipBase, SURFACE_2),
        (QtGui.QPalette.ToolTipText, TEXT), (QtGui.QPalette.PlaceholderText, MUTED),
    ]:
        pal.setColor(role, QtGui.QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    pg.setConfigOptions(antialias=True, background=SURFACE, foreground=MUTED)


def repolish(w: QtWidgets.QWidget) -> None:
    """Re-apply the style sheet after a dynamic property change."""
    w.style().unpolish(w)
    w.style().polish(w)


def card(parent: QtWidgets.QWidget | None = None) -> QtWidgets.QFrame:
    f = QtWidgets.QFrame(parent)
    f.setObjectName("card")
    return f


def label(text: str, obj: str = "", parent: QtWidgets.QWidget | None = None) -> QtWidgets.QLabel:
    lab = QtWidgets.QLabel(text, parent)
    if obj:
        lab.setObjectName(obj)
    return lab
