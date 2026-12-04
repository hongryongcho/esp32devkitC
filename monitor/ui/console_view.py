"""Raw serial console with per-category filters, command input and history."""
from __future__ import annotations

import time

from PySide6 import QtCore, QtGui, QtWidgets

# category -> (checkbox label, color or None for default)
CATEGORIES = {
    "in":     ("입력 in", "#81c784"),
    "out":    ("출력 out", "#ffb74d"),
    "status": ("상세 상태(기존 JSON)", None),
    "rsp":    ("응답", "#ce93d8"),
    "text":   ("텍스트 로그", "#bdbdbd"),
}


class HistoryLineEdit(QtWidgets.QLineEdit):
    def __init__(self) -> None:
        super().__init__()
        self._history: list[str] = []
        self._pos = 0

    def push(self, text: str) -> None:
        if text and (not self._history or self._history[-1] != text):
            self._history.append(text)
        self._pos = len(self._history)

    def keyPressEvent(self, e: QtGui.QKeyEvent) -> None:
        if e.key() == QtCore.Qt.Key_Up and self._history:
            self._pos = max(0, self._pos - 1)
            self.setText(self._history[self._pos])
        elif e.key() == QtCore.Qt.Key_Down and self._history:
            self._pos = min(len(self._history), self._pos + 1)
            self.setText(self._history[self._pos] if self._pos < len(self._history) else "")
        else:
            super().keyPressEvent(e)


class ConsoleView(QtWidgets.QWidget):
    command = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QtWidgets.QVBoxLayout(self)

        opts = QtWidgets.QHBoxLayout()
        opts.addWidget(QtWidgets.QLabel("표시:"))
        self._show: dict[str, QtWidgets.QCheckBox] = {}
        for key, (label, color) in CATEGORIES.items():
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(True)
            if color:
                cb.setStyleSheet(f"color:{color}; font-weight:bold;")
            opts.addWidget(cb)
            self._show[key] = cb
        opts.addSpacing(16)
        self._show_ts = QtWidgets.QCheckBox("시각 표시")
        self._show_ts.setChecked(True)
        self._pause = QtWidgets.QCheckBox("일시정지")
        b_clear = QtWidgets.QPushButton("지우기")
        opts.addWidget(self._show_ts)
        opts.addWidget(self._pause)
        opts.addStretch(1)
        opts.addWidget(b_clear)
        lay.addLayout(opts)

        self._text = QtWidgets.QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setMaximumBlockCount(5000)
        self._text.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont))
        self._text.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        b_clear.clicked.connect(self._text.clear)
        lay.addWidget(self._text, 1)

        row = QtWidgets.QHBoxLayout()
        self._input = HistoryLineEdit()
        self._input.setPlaceholderText(
            '명령 입력 (예: ba+get=0,0,0  또는  {"v":1,"t":"cfg.rate.get"})  — Enter 전송, ↑/↓ 이전 명령')
        self._input.returnPressed.connect(self._on_send)
        b_send = QtWidgets.QPushButton("전송")
        b_send.clicked.connect(self._on_send)
        row.addWidget(self._input, 1)
        row.addWidget(b_send)
        lay.addLayout(row)

    def _on_send(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._input.push(text)
        self._input.clear()
        self.command.emit(text)

    def _append(self, ts: float, prefix: str, line: str, color: str | None) -> None:
        if self._pause.isChecked():
            return
        stamp = ""
        if self._show_ts.isChecked():
            stamp = time.strftime("%H:%M:%S", time.localtime(ts)) + f".{int((ts % 1) * 1000):03d} "
        sb = self._text.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        cur = self._text.textCursor()
        cur.movePosition(QtGui.QTextCursor.End)
        fmt = QtGui.QTextCharFormat()
        if color:
            fmt.setForeground(QtGui.QColor(color))
        if not self._text.document().isEmpty():
            cur.insertBlock()
        cur.insertText(f"{stamp}{prefix}{line}", fmt)
        if at_bottom:
            sb.setValue(sb.maximum())

    def append_rx(self, ts: float, line: str, category: str) -> None:
        """category: in | out | status | rsp | text (json/msg are shown as text)."""
        if category not in CATEGORIES:
            category = "text"
        if not self._show[category].isChecked():
            return
        self._append(ts, "", line, CATEGORIES[category][1])

    def append_tx(self, ts: float, line: str) -> None:
        self._append(ts, "> ", line, "#4fc3f7")

    def append_info(self, msg: str) -> None:
        self._append(time.time(), "# ", msg, "#fff176")
