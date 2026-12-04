"""Log review: open a recorded .sqlite file, plot it, list state changes, export CSV."""
from __future__ import annotations

import bisect
import time
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtWidgets

from core.protocol import in_to_values
from core.recorder import export_rows_csv, load_in, load_out, load_status, load_text
from ui.trend_plot import TrendPlot


def _fmt(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def _body(msg: dict[str, Any]) -> dict[str, Any]:
    d = msg.get("d")
    return d if isinstance(d, dict) else {}


class LogReviewView(QtWidgets.QWidget):
    def __init__(self, log_dir: Path, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._log_dir = Path(log_dir)
        self._path: Path | None = None
        self._tables: dict[str, list] = {}

        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        b_open = QtWidgets.QPushButton("로그 열기…")
        b_open.clicked.connect(self._on_open)
        self._b_csv = QtWidgets.QPushButton("CSV 내보내기…")
        self._b_csv.setEnabled(False)
        self._b_csv.clicked.connect(self._on_export)
        self._info = QtWidgets.QLabel("열린 로그 없음")
        top.addWidget(b_open)
        top.addWidget(self._b_csv)
        top.addWidget(self._info, 1)
        lay.addLayout(top)

        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self._plot = TrendPlot(live=False)
        split.addWidget(self._plot)

        tabs = QtWidgets.QTabWidget()
        self._trans = QtWidgets.QTableWidget(0, 3)
        self._trans.setHorizontalHeaderLabels(["시각", "state", "name"])
        self._trans.horizontalHeader().setStretchLastSection(True)
        self._trans.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tabs.addTab(self._trans, "상태 전환")
        self._text = QtWidgets.QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
        tabs.addTab(self._text, "텍스트 로그 / 송수신 명령")
        split.addWidget(tabs)
        split.setSizes([500, 200])
        lay.addWidget(split, 1)

    def _on_open(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "로그 열기", str(self._log_dir), "Monitor log (*.sqlite)")
        if path:
            self.open_file(Path(path))

    def open_file(self, path: Path) -> None:
        try:
            status = load_status(path)
            ins = load_in(path)
            outs = load_out(path)
            texts = load_text(path)
        except Exception as exc:  # corrupt / not a monitor log
            QtWidgets.QMessageBox.warning(self, "로그 열기 실패", str(exc))
            return
        self._path = path
        self._tables = {"status": status, "in": ins, "out": outs}

        # State timeline: prefer the out stream, else legacy status.
        if outs:
            timeline = [(ts, _body(m).get("st"), "") for ts, m in outs]
        else:
            timeline = [(ts, d.get("state"), str(d.get("name", ""))) for ts, d in status]
        t_keys = [ts for ts, _, _ in timeline]

        def state_at(ts: float) -> Any:
            i = bisect.bisect_right(t_keys, ts) - 1
            return timeline[i][1] if i >= 0 else None

        # current firmware's status has no "state" (out.st carries it): take it from the timeline
        names = {d.get("state", state_at(ts)): str(d.get("name", "")) for ts, d in status}

        # Temperatures: prefer the in stream (faster), else legacy status.
        if ins:
            samples = []
            for ts, m in ins:
                v = in_to_values(_body(m))
                samples.append((ts, {"tc": v["tc"], "temp": v["temp"], "state": state_at(ts)}))
            source = "in 스트림"
        else:
            samples = status
            source = "상세 상태"
        self._plot.set_samples(samples)

        all_ts = [r[0] for r in status + ins + outs]
        span = f"{_fmt(min(all_ts))} ~ {_fmt(max(all_ts))}" if all_ts else "데이터 없음"
        self._info.setText(f"{path.name}  |  in {len(ins)} · out {len(outs)} · 상세 {len(status)}건  |  "
                           f"그래프: {source}  |  {span}")
        self._b_csv.setEnabled(bool(all_ts))

        self._trans.setRowCount(0)
        prev = object()
        for ts, st, name in timeline:
            if st != prev:
                r = self._trans.rowCount()
                self._trans.insertRow(r)
                self._trans.setItem(r, 0, QtWidgets.QTableWidgetItem(_fmt(ts)))
                self._trans.setItem(r, 1, QtWidgets.QTableWidgetItem(str(st)))
                self._trans.setItem(r, 2, QtWidgets.QTableWidgetItem(name or names.get(st, "")))
                prev = st
        self._trans.resizeColumnsToContents()

        self._text.setPlainText("\n".join(
            f"{_fmt(ts)} {'>' if direction == 'tx' else ' '} {line}" for ts, direction, line in texts))

    def _on_export(self) -> None:
        if self._path is None:
            return
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(self, "CSV 저장 폴더", str(self._path.parent))
        if not out_dir:
            return
        written = []
        for key, rows in self._tables.items():
            if not rows:
                continue
            # Streams: export the "d" body plus seq/device time; legacy status as-is.
            if key in ("in", "out"):
                rows = [(ts, {"s": m.get("s"), "dev_ts": m.get("ts"), **_body(m)}) for ts, m in rows]
            out = Path(out_dir) / f"{self._path.stem}_{key}.csv"
            n = export_rows_csv(rows, out)
            written.append(f"{out.name}: {n}행")
        QtWidgets.QMessageBox.information(self, "CSV 내보내기", "\n".join(written) or "내보낼 데이터 없음")

