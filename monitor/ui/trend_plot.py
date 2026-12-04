"""Time-based temperature trend + state step plot (shared by live and log review)."""
from __future__ import annotations

import math
from typing import Any

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from core.channels import TC_NAMES, TEMP_NAMES

# (json key, index, label)
SERIES: list[tuple[str, int, str]] = (
    [("tc", i, n) for i, n in enumerate(TC_NAMES)]
    + [("temp", i, n) for i, n in enumerate(TEMP_NAMES)]
)

WINDOWS = [("1분", 60), ("5분", 300), ("30분", 1800), ("2시간", 7200), ("전체", 0)]

INVALID_BELOW = -900.0   # firmware uses -999 for "no value"


def _num(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return math.nan
    return math.nan if f <= INVALID_BELOW else f


class TrendPlot(QtWidgets.QWidget):
    def __init__(self, live: bool, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._live = live
        self._t: list[float] = []
        self._state: list[float] = []
        self._vals: dict[tuple[str, int], list[float]] = {(k, i): [] for k, i, _ in SERIES}
        self._dirty = False

        # --- left: series selection -------------------------------------
        side = QtWidgets.QVBoxLayout()
        self._checks: dict[tuple[str, int], QtWidgets.QCheckBox] = {}
        for n, (k, i, label) in enumerate(SERIES):
            cb = QtWidgets.QCheckBox(label)
            cb.setChecked(k == "tc")          # TC on by default, NTC temps off
            color = pg.intColor(n, hues=len(SERIES))
            cb.setStyleSheet(f"color: {color.name()}; font-weight: bold;")
            cb.toggled.connect(self._apply_visibility)
            side.addWidget(cb)
            self._checks[(k, i)] = cb
        side.addSpacing(8)
        if live:
            side.addWidget(QtWidgets.QLabel("표시 구간"))
            self._window = QtWidgets.QComboBox()
            for label, sec in WINDOWS:
                self._window.addItem(label, sec)
            self._window.setCurrentIndex(1)
            self._window.currentIndexChanged.connect(lambda _: self._mark_dirty())
            side.addWidget(self._window)
            self._follow = QtWidgets.QCheckBox("최신값 따라가기")
            self._follow.setChecked(True)
            side.addWidget(self._follow)
        btn_fit = QtWidgets.QPushButton("전체 보기")
        btn_fit.clicked.connect(self._fit_all)
        side.addWidget(btn_fit)
        side.addStretch(1)

        # --- right: plots -----------------------------------------------
        self._glw = pg.GraphicsLayoutWidget()
        self._p_temp = self._glw.addPlot(row=0, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self._p_temp.setLabel("left", "온도", units="°C")
        self._p_temp.showGrid(x=True, y=True, alpha=0.3)
        self._p_temp.addLegend(offset=(10, 10))
        self._p_state = self._glw.addPlot(row=1, col=0, axisItems={"bottom": pg.DateAxisItem()})
        self._p_state.setLabel("left", "state")
        self._p_state.showGrid(x=True, y=True, alpha=0.3)
        self._p_state.setXLink(self._p_temp)
        self._glw.ci.layout.setRowStretchFactor(0, 3)
        self._glw.ci.layout.setRowStretchFactor(1, 1)

        self._curves: dict[tuple[str, int], pg.PlotDataItem] = {}
        for n, (k, i, label) in enumerate(SERIES):
            pen = pg.mkPen(pg.intColor(n, hues=len(SERIES)), width=2)
            self._curves[(k, i)] = self._p_temp.plot([], [], pen=pen, name=label)
        self._state_curve = self._p_state.plot([], [], pen=pg.mkPen("w", width=2), stepMode="left")

        lay = QtWidgets.QHBoxLayout(self)
        lay.addLayout(side)
        lay.addWidget(self._glw, 1)
        self._apply_visibility()

        if live:
            self._timer = QtCore.QTimer(self)
            self._timer.timeout.connect(self.refresh)
            self._timer.start(500)

    # ------------------------------------------------------------------
    def clear(self) -> None:
        self._t.clear()
        self._state.clear()
        for v in self._vals.values():
            v.clear()
        self._dirty = True
        self.refresh()

    def add_sample(self, ts: float, d: dict[str, Any]) -> None:
        self._t.append(ts)
        self._state.append(_num(d.get("state")))
        for (k, i), arr in self._vals.items():
            src = d.get(k)
            arr.append(_num(src[i]) if isinstance(src, list) and i < len(src) else math.nan)
        self._dirty = True

    def set_samples(self, rows: list[tuple[float, dict[str, Any]]]) -> None:
        self._t.clear()
        self._state.clear()
        for v in self._vals.values():
            v.clear()
        for ts, d in rows:
            self.add_sample(ts, d)
        self.refresh()
        self._fit_all()

    # ------------------------------------------------------------------
    def _mark_dirty(self) -> None:
        self._dirty = True

    def _apply_visibility(self) -> None:
        for key, cb in self._checks.items():
            self._curves[key].setVisible(cb.isChecked())

    def refresh(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        t = self._t
        for key, curve in self._curves.items():
            curve.setData(t, self._vals[key], connect="finite")
        self._state_curve.setData(t, self._state, stepMode="left", connect="finite")
        if self._live and t and self._follow.isChecked():
            span = self._window.currentData()
            x1 = t[-1]
            x0 = t[0] if span == 0 else max(t[0], x1 - span)
            self._p_temp.setXRange(x0, x1 + 1, padding=0.02)
            self._p_temp.enableAutoRange(axis="y")
            self._p_state.enableAutoRange(axis="y")

    def _fit_all(self) -> None:
        self._p_temp.enableAutoRange()
        self._p_state.enableAutoRange()
        if self._live:
            self._follow.setChecked(False)
