"""Operation tab: process panel on top; below it two sub-tabs:
"장비 화면" (BBQ diagram with live values + state details) and "I/O 상세" (all lamps and analog values)."""
from __future__ import annotations

from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from core import channels as ch
from ui import theme
from ui.bbq_diagram import BbqDiagram
from ui.process_view import ProcessPanel
from ui.recipe_store import RecipeStore

TABLE_GROUPS = [("tc", "TC", ch.TC_NAMES, "°C"), ("temp", "NTC", ch.TEMP_NAMES, "°C"),
                ("adc", "ADC", ch.ADC_NAMES, "V"), ("int_dac", "INT DAC", ch.INT_DAC_NAMES, ""),
                ("ext_dac", "EXT DAC", ch.EXT_DAC_NAMES, "")]


class Lamp(QtWidgets.QPushButton):
    def __init__(self, label: str, clickable: bool) -> None:
        super().__init__(label)
        self.state: bool | None = None
        self._styled = False
        self.setMinimumSize(92, 30)
        self.setCursor(QtCore.Qt.PointingHandCursor if clickable else QtCore.Qt.ArrowCursor)
        if not clickable:
            self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.set_state(None)

    def set_state(self, on: bool | None) -> None:
        if on == self.state and self._styled:
            return
        self._styled = True
        self.state = on
        if on:
            st = f"background:{theme.OK}; color:#08130d; border:1px solid {theme.OK};"
        elif on is None:
            st = f"background:transparent; color:#5d6472; border:1px dashed {theme.BORDER};"
        else:
            st = f"background:{theme.SURFACE_2}; color:{theme.MUTED}; border:1px solid {theme.BORDER};"
        self.setStyleSheet(f"QPushButton{{{st} border-radius:6px; font-weight:600; font-size:9pt;"
                           f" padding:2px 6px;}} QPushButton:hover{{border-color:{theme.ACCENT};}}")


class OperationView(QtWidgets.QWidget):
    command = QtCore.Signal(str)              # raw line (ba+...)
    manual_changed = QtCore.Signal(bool)      # "출력 수동 제어" on/off -> board manual output hold

    def __init__(self, store: RecipeStore, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._state_names: dict[int, str] = dict(ch.STATE_NAMES)
        self.legacy_active = False               # set by MainWindow: legacy status seen recently
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 8)

        self.process = ProcessPanel(store)
        self.process.command.connect(self.command)

        # ================= sub-tab 1: equipment diagram + state details =================
        equip = QtWidgets.QWidget()
        eq = QtWidgets.QHBoxLayout(equip)
        eq.setContentsMargins(0, 10, 0, 0)
        eq.setSpacing(10)
        dcard = theme.card()
        dl = QtWidgets.QVBoxLayout(dcard)
        dl.setContentsMargins(14, 10, 14, 10)
        head = QtWidgets.QHBoxLayout()
        head.addWidget(theme.label("장비 화면", "h2"))
        head.addSpacing(12)
        for text, color in (("● ON (동작 중)", theme.OK), ("● OFF", "#6b7383"), ("◌ 미수신", theme.MUTED)):
            lg = QtWidgets.QLabel(text)
            lg.setStyleSheet(f"color:{color}; font-size:9pt;")
            head.addWidget(lg)
        head.addStretch(1)
        self._manual_diag = QtWidgets.QCheckBox("출력 수동 제어 (아이콘 클릭으로 ON/OFF)")
        self._manual_diag.setToolTip("IDLE_WAIT에서는 보드가 출력(릴레이/FET/DAC)을 건드리지 않고 설정값을 유지합니다.\n"
                                     "다른 단계에서는 알고리즘이 매 주기 출력을 다시 씁니다.\n"
                                     "모니터가 3분마다 갱신하며, 5분 동안 갱신이 없으면(모니터 종료 등) 보드가 수동 제어를 끄고 릴레이·FET를 OFF 합니다.\n"
                                     "체크를 풀거나 연결을 끊어도 릴레이·FET가 OFF 됩니다.")
        head.addWidget(self._manual_diag)
        self._hold_lbl = QtWidgets.QLabel()
        head.addWidget(self._hold_lbl)
        self._manual_on = False
        self._set_hold_label(None)
        dl.addLayout(head)
        self.diagram = BbqDiagram()
        self.diagram.toggle.connect(self._on_diag_toggle)
        self._cur_state: int | None = None       # board state (out.st / status), for the manual-click warning
        self._skip_run_warn = False              # "이번 연결 동안 다시 묻지 않기"
        dl.addWidget(self.diagram, 1)

        # ---------------- left: outputs + state details + manual commands ----------------
        side = QtWidgets.QWidget()
        side.setFixedWidth(330)
        left = QtWidgets.QVBoxLayout(side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(10)
        eq.addWidget(side, 0)
        eq.addWidget(dcard, 1)
        left.addWidget(self.process.output_card)
        self._ig_board = False             # ignition minimums came from the board (status ig_t1/ig_t2)
        self.process.ignite_min.connect(self._on_recipe_ignite_min)
        g_state = QtWidgets.QGroupBox("상태 상세")
        form = QtWidgets.QFormLayout(g_state)
        form.setLabelAlignment(QtCore.Qt.AlignRight)
        form.setHorizontalSpacing(14)
        self._lbl: dict[str, QtWidgets.QLabel] = {}
        for key, title in [("state", "State"), ("time", "상태 경과"), ("rtc", "RTC"),
                           ("ig", "점화기"), ("ig_onoff", "점화 ON/OFF"), ("ig_t", "점화 T1/T2"),
                           ("remain", "남은 시간"), ("end", "종료 예정"), ("err", "에러"),
                           ("err_hist", "에러 이력")]:
            lab = QtWidgets.QLabel("-")
            lab.setWordWrap(True)              # long values (에러 상세 등) wrap instead of being clipped
            lab.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
            lab.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            name = theme.label(title, "muted")
            form.addRow(name, lab)
            self._lbl[key] = lab
        self._lbl["state"].setStyleSheet("font-weight:700;")
        left.addWidget(g_state)

        g_cmd = QtWidgets.QGroupBox("수동 명령")
        cl = QtWidgets.QGridLayout(g_cmd)
        self._run_combo = QtWidgets.QComboBox()
        for target, name in ch.RUN_TARGETS:
            self._run_combo.addItem(f"{target}: {name}", target)
        b_run = QtWidgets.QPushButton("상태 전환")
        b_run.clicked.connect(self._on_run)
        cl.addWidget(self._run_combo, 0, 0)
        cl.addWidget(b_run, 0, 1)
        b_get = QtWidgets.QPushButton("설정 상태 조회 (ba+get=0)")
        b_get.clicked.connect(lambda: self.command.emit(ch.cmd_get(0)))
        cl.addWidget(b_get, 1, 0, 1, 2)
        left.addWidget(g_cmd)
        left.addStretch(1)

        # ================= sub-tab 2: all I/O =================
        details = QtWidgets.QWidget()
        root = QtWidgets.QHBoxLayout(details)
        root.setContentsMargins(0, 10, 0, 0)
        root.setSpacing(10)

        # ---------------- middle: digital I/O ----------------
        g_io = QtWidgets.QGroupBox("디지털 I/O")
        mid = QtWidgets.QVBoxLayout(g_io)
        self._manual = QtWidgets.QCheckBox("출력 수동 제어 허용 (램프 클릭 시 ON/OFF 명령 전송)")
        self._manual.setToolTip("알고리즘이 매 주기 출력을 다시 쓰는 상태에서는 수동 명령이 덮어써질 수 있습니다.")
        mid.addWidget(self._manual)
        io = QtWidgets.QGridLayout()
        io.setHorizontalSpacing(6)
        io.setVerticalSpacing(6)
        self._row = 0
        self._relay = self._lamp_row(io, "Relay", ch.RELAY_NAMES, ch.SET_RELAY)
        self._fet = self._lamp_row(io, "FET", ch.FET_NAMES, ch.SET_FET)
        self._gpo = self._lamp_row(io, "GPO", ch.GPO_NAMES, ch.SET_GPO)
        self._led = self._lamp_row(io, "LED", ch.LED_NAMES, None)
        self._gpi = self._lamp_row(io, "GPI", ch.GPI_NAMES, None)
        mid.addLayout(io)
        mid.addStretch(1)
        self._manual.toggled.connect(self._on_manual)
        self._manual_diag.toggled.connect(self._on_manual)
        root.addWidget(g_io, 0)

        # ---------------- right: analog table ----------------
        self._row_of: dict[tuple[str, int], int] = {}
        n_rows = sum(len(names) for _, _, names, _ in TABLE_GROUPS)
        self._table = QtWidgets.QTableWidget(n_rows, 4)
        self._table.setHorizontalHeaderLabels(["그룹", "채널", "값", "단위"])
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(24)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        mono = QtGui.QFont("Consolas", 10)
        r = 0
        for key, gname, names, unit in TABLE_GROUPS:
            for i, n in enumerate(names):
                self._row_of[(key, i)] = r
                g = QtWidgets.QTableWidgetItem(gname)
                g.setForeground(QtGui.QColor(theme.MUTED))
                self._table.setItem(r, 0, g)
                self._table.setItem(r, 1, QtWidgets.QTableWidgetItem(n))
                it = QtWidgets.QTableWidgetItem("-")
                it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                it.setFont(mono)
                self._table.setItem(r, 2, it)
                u = QtWidgets.QTableWidgetItem(unit)
                u.setForeground(QtGui.QColor(theme.MUTED))
                self._table.setItem(r, 3, u)
                r += 1
        self._table.resizeColumnsToContents()
        self._table.setColumnWidth(2, 90)
        self._table.horizontalHeader().setStretchLastSection(True)
        g_an = QtWidgets.QGroupBox("아날로그")
        al = QtWidgets.QVBoxLayout(g_an)
        al.addWidget(self._table)
        root.addWidget(g_an, 1)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(details)
        sub = QtWidgets.QTabWidget()
        sub.addTab(equip, "장비 화면")
        sub.addTab(scroll, "I/O 상세")
        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        split.addWidget(self.process)
        split.addWidget(sub)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        outer.addWidget(split)

    # ------------------------------------------------------------------ lamps / commands
    def _lamp_row(self, grid: QtWidgets.QGridLayout, title: str,
                  names: list[str], set_code: int | None) -> list[Lamp]:
        per_row = 4
        lab = theme.label(title, "muted")
        grid.addWidget(lab, self._row, 0, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        lamps = []
        for i, n in enumerate(names):
            lamp = Lamp(n, clickable=set_code is not None)
            lamp.setToolTip(f"{title} ch{i}: {n}")
            if set_code is not None:
                lamp.clicked.connect(lambda _=False, c=set_code, idx=i, l=lamp: self._on_lamp(c, idx, l))
            grid.addWidget(lamp, self._row + i // per_row, 1 + i % per_row)
            lamps.append(lamp)
        self._row += (len(names) + per_row - 1) // per_row
        return lamps

    def _on_manual(self, on: bool) -> None:
        for cb in (self._manual, self._manual_diag):
            if cb.isChecked() != on:
                cb.setChecked(on)
        self.diagram.manual = on
        if on != self._manual_on:
            self._manual_on = on
            self._set_hold_label(None)
            self.manual_changed.emit(on)

    @property
    def manual_on(self) -> bool:
        return self._manual_on

    def _set_hold_label(self, active: bool | None) -> None:
        """Board manual output hold, from out.mh (None: unknown / older firmware)."""
        if not self._manual_on:
            text, color = "", theme.MUTED
        elif active is None:
            text, color = "보드 유지: 확인 중…", theme.MUTED
        elif active:
            text, color = "● 보드가 출력 유지 중 (IDLE_WAIT)", theme.OK
        else:
            text, color = "● IDLE_WAIT 아님: 알고리즘이 출력 제어", theme.WARN
        self._hold_lbl.setText(text)
        self._hold_lbl.setStyleSheet(f"color:{color}; font-weight:700;")

    def set_hold_unsupported(self) -> None:
        """Board firmware has no manual output hold: IDLE_WAIT keeps switching IGNITOR / LIQ_PUMP off."""
        if self._manual_on:
            self._hold_lbl.setText("● 보드 펌웨어가 수동 유지 미지원: F/W 업데이트 필요")
            self._hold_lbl.setStyleSheet(f"color:{theme.ERR}; font-weight:700;")

    def _on_lamp(self, code: int, idx: int, lamp: Lamp) -> None:
        if not self._manual.isChecked() or not self._confirm_manual_in_run():
            return
        self.command.emit(ch.cmd_set(code, idx, 0 if lamp.state else 1))

    def _on_diag_toggle(self, code: int, idx: int, val: int) -> None:
        if self._confirm_manual_in_run():
            self.command.emit(ch.cmd_set(code, idx, val))

    def _confirm_manual_in_run(self) -> bool:
        """The board keeps manual outputs only in IDLE_WAIT. During a run the algorithm rewrites the
        outputs it controls every second, so a click there shows briefly and then reverts."""
        st = self._cur_state
        if st is None or st == 1000 or self._skip_run_warn:
            return True
        name = self._state_names.get(st, str(st))
        box = QtWidgets.QMessageBox(
            QtWidgets.QMessageBox.Warning, "운전 중 수동 제어",
            f"보드가 지금 {st} {name} 단계입니다.\n\n"
            "수동 출력 유지는 대기(IDLE_WAIT)에서만 적용됩니다. 운전 중에는 알고리즘이 1초마다 출력을 다시 쓰므로\n"
            "점화기 · 에어펌프 · 히터 · 스프레이처럼 지금 단계의 알고리즘이 제어하는 출력은 곧 원래 상태로 돌아갑니다.\n"
            "(알고리즘이 쓰지 않는 출력은 바뀐 상태로 남습니다.)\n\n"
            "출력을 직접 시험하려면 [정지] 후 대기 상태에서 하세요. 그래도 보낼까요?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, self)
        cb = QtWidgets.QCheckBox("이번 연결 동안 다시 묻지 않기")
        box.setCheckBox(cb)
        ok = box.exec() == QtWidgets.QMessageBox.Yes
        if ok and cb.isChecked():
            self._skip_run_warn = True
        return ok

    def _on_run(self) -> None:
        target = self._run_combo.currentData()
        text = self._run_combo.currentText()
        ans = QtWidgets.QMessageBox.question(self, "상태 전환", f"보드 상태를 '{text}'(으)로 전환할까요?")
        if ans == QtWidgets.QMessageBox.Yes:
            self.command.emit(ch.cmd_run(target))

    # ------------------------------------------------------------------ updates
    def set_connected(self, on: bool) -> None:
        self.process.set_connected(on)
        if not on:
            self.diagram.clear()
            self._ig_board = False
            self._cur_state = None
            self._skip_run_warn = False
            self._on_manual(False)         # a new session starts under algorithm control

    def _on_recipe_ignite_min(self, t1: float, t2: float) -> None:
        if not self._ig_board:
            self.diagram.set_ignite_min(t1, t2)

    def _set_lamps(self, lamps: list[Lamp], vals: Any) -> None:
        for i, lamp in enumerate(lamps):
            lamp.set_state(bool(vals[i]) if isinstance(vals, list) and i < len(vals) else None)

    def _set_values(self, key: str, vals: Any) -> None:
        if not isinstance(vals, list):
            return
        for i, v in enumerate(vals):
            r = self._row_of.get((key, i))
            if r is None:
                continue
            self._table.item(r, 2).setText(f"{v:.2f}" if isinstance(v, float) else str(v))

    def _set_state(self, st: Any, name: str | None = None) -> None:
        if isinstance(st, int):
            self._cur_state = st
        if name and isinstance(st, int):
            self._state_names[st] = name
        if name is None and isinstance(st, int):
            name = self._state_names.get(st, "")
        self._lbl["state"].setText(f"{st}  {name or ''}")

    def _set_err(self, code: Any, detail: str = "") -> None:
        self._lbl["err"].setText(detail or f"code={code}")
        self._lbl["err"].setStyleSheet(f"color:{theme.ERR}; font-weight:bold;" if code else "")

    def update_in(self, v: dict[str, Any]) -> None:
        """v: core.protocol.in_to_values() result."""
        for key in ("tc", "temp", "adc"):
            self._set_values(key, v.get(key))
        self._set_lamps(self._gpi, v.get("gpi"))
        self.diagram.set_values(tc=v.get("tc"), temp=v.get("temp"), adc=v.get("adc"))
        self.process.update_in(v)

    def update_out(self, v: dict[str, Any], ts: float) -> None:
        """v: core.protocol.out_to_values() result."""
        self._set_state(v.get("state"))
        if v.get("ig") is not None:
            self._lbl["ig"].setText(str(v["ig"]))
        # The legacy status carries a decoded error (name/module/...); only fall back
        # to the bare out.err code when that stream is not running.
        if v.get("err") is not None and not self.legacy_active:
            self._set_err(v["err"])
        if v.get("manual_hold") is not None:
            self._set_hold_label(bool(v["manual_hold"]))
        elif self._manual_on:
            self.set_hold_unsupported()       # out without "mh": firmware predates manual hold
        self._set_lamps(self._relay, v.get("relay"))
        self._set_lamps(self._fet, v.get("fet"))
        self._set_lamps(self._led, v.get("led"))
        self._set_lamps(self._gpo, v.get("gpo"))
        self._set_values("ext_dac", v.get("ext_dac"))
        self._set_values("int_dac", [float(x) for x in v.get("int_dac", [])])
        self.diagram.set_values(relay=v.get("relay"), fet=v.get("fet"), led=v.get("led"))
        self.process.update_out(v, ts)

    def update_status(self, d: dict[str, Any], ts: float) -> None:
        """Legacy debug status JSON (all fields, 1 s)."""
        L = self._lbl
        self._set_state(d.get("state"), str(d.get("name", "")))
        L["time"].setText(f"{d.get('time', '-')} s")
        L["rtc"].setText(str(d.get("rtc_time", "-")))
        if "ig_nm" in d:
            L["ig"].setText(f"{d['ig_nm']}" + (f" (st={d['ig_st']})" if "ig_st" in d else ""))
        L["ig_onoff"].setText(f"{d.get('ig_on', '-')} / {d.get('ig_off', '-')}")
        L["ig_t"].setText(f"{d.get('ig_t1', '-')} / {d.get('ig_t2', '-')} °C")
        if isinstance(d.get("ig_t1"), (int, float)) and isinstance(d.get("ig_t2"), (int, float)):
            self._ig_board = True          # board's active recipe wins over the PC's recipe store
            self.diagram.set_ignite_min(d["ig_t1"], d["ig_t2"])
        L["remain"].setText(f"{d.get('remain', '-')} s")
        L["end"].setText(str(d.get("end", "")) or "-")
        code = d.get("err_code", 0)
        self._set_err(code, f"{d.get('err_name', '-')}  code={code} module={d.get('err_module', '-')} "
                            f"src={d.get('err_source', '-')} no={d.get('err_number', '-')}")
        L["err_hist"].setText(f"{d.get('err_hist_count', 0)}건  state={d.get('err_hist_state', [])}")
        for lamps, key in [(self._relay, "relay"), (self._fet, "fet"), (self._gpo, "gpo"),
                           (self._led, "led"), (self._gpi, "gpi")]:
            self._set_lamps(lamps, d.get(key))
        for key, _, _, _ in TABLE_GROUPS:
            self._set_values(key, d.get(key))
        self.diagram.set_values(**{k: d.get(k) for k in ("tc", "temp", "adc", "relay", "fet", "led")})
        self.process.update_status(d, ts)
