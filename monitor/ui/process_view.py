"""Process panel for the Operation tab: start/stop, stage pipeline, key temperatures and outputs.

Stage flow follows the Batagota state machine (src/batagota.cpp):
  IDLE -> FIRE (smoke_enable=1) -> HEAT -> COOK -> RAP (holding params) -> DRY -> IDLE
"""
from __future__ import annotations

import math
import time
from typing import Any

from PySide6 import QtCore, QtWidgets

from core import channels as ch
from core import recipe as rc
from ui import theme
from ui.recipe_store import RecipeStore

# pipeline stage key -> (title, subtitle)
PIPE = [
    ("fire", "점화", "FIRE"),
    ("heat", "승온", "HEAT"),
    ("cook", "조리", "COOK"),
    ("hold", "보온", "RAP"),
    ("dry", "건조", "DRY"),
    ("done", "완료", "IDLE"),
]
PROCESS = {"fire", "heat", "cook", "hold", "dry"}
STAGE_COLOR = {"fire": "#ff7a45", "heat": theme.WARN, "cook": theme.ACCENT, "hold": "#a78bfa",
               "dry": "#22c3d6", "done": theme.OK, "idle": theme.IDLE, "start": theme.IDLE,
               "reset": theme.ERR, "oil": "#d4a72c"}

# outputs shown as chips: (label, source, index)
OUTPUTS = [("히터 1", "relay", 0), ("히터 2", "relay", 1), ("점화기", "relay", 2), ("에어펌프", "relay", 3),
           ("배기 펌프", "relay", 4), ("스프레이", "relay", 5), ("순환 팬", "relay", 6),
           ("공기 팬", "fet", 0), ("연기 팬", "fet", 1)]


def stage_of(st: int) -> str:
    if st == 4003:                     # COOK_HOLD uses holding parameters
        return "hold"
    return {0: "start", 1000: "idle", 2000: "fire", 3000: "heat", 4000: "cook", 5000: "oil",
            6000: "hold", 7000: "dry", 8000: "reset"}.get((st // 1000) * 1000, "start")


def fmt_dur(sec: float | None) -> str:
    if sec is None or sec < 0 or math.isnan(sec):
        return "--:--"
    sec = int(sec)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _num(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return math.nan
    return math.nan if f <= -900 else f


# ====================================================================== widgets
def _err_hist_lines(d: dict[str, Any]) -> list[str]:
    """Status err_hist_* -> one text line per recorded error (src/batagota.cpp printDebugJSON).
    The raw code is [31:16]=channel, [15:0]=state for state errors."""
    try:
        n = int(d.get("err_hist_count") or 0)
    except (TypeError, ValueError):
        return []
    states, chans = d.get("err_hist_state") or [], d.get("err_hist_channel") or []
    out = []
    for i in range(min(n, len(states))):
        st = int(states[i])
        chn = int(chans[i]) if i < len(chans) else 0xFFFF
        name = ch.STATE_NAMES.get(st, str(st))
        chan = "" if chn == 0xFFFF else f"  채널 {chn}"
        out.append(f"  {i + 1}. {name}{chan}  (code {(chn << 16) | st})")
    return out


class StageCard(QtWidgets.QFrame):
    def __init__(self, n: int, key: str, title: str, sub: str) -> None:
        super().__init__()
        self.key = key
        self.setMinimumWidth(150)
        self.setMinimumHeight(150)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)
        top = QtWidgets.QHBoxLayout()
        self.badge = QtWidgets.QLabel(str(n))
        self.badge.setFixedSize(26, 26)
        self.badge.setAlignment(QtCore.Qt.AlignCenter)
        top.addWidget(self.badge)
        t = QtWidgets.QVBoxLayout()
        t.setSpacing(0)
        self.title = theme.label(title, "h2")
        t.addWidget(self.title)
        t.addWidget(theme.label(sub, "muted"))
        top.addLayout(t, 1)
        self.status = QtWidgets.QLabel("")
        top.addWidget(self.status, 0, QtCore.Qt.AlignTop)
        lay.addLayout(top)
        self.state = theme.label("", "muted")
        self.detail = QtWidgets.QLabel("")
        self.detail.setWordWrap(True)
        lay.addWidget(self.state)
        lay.addWidget(self.detail)
        lay.addStretch(1)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setFixedHeight(8)
        lay.addWidget(self.bar)
        self.time = theme.label("", "muted")
        lay.addWidget(self.time)
        self._look = ""
        self.set_look("pending")

    def set_look(self, look: str) -> None:
        """pending | active | done | skipped | error | aborted"""
        if look == self._look:
            return
        self._look = look
        c = STAGE_COLOR.get(self.key, theme.ACCENT)
        border, bg, badge_bg, badge_fg, status = theme.BORDER, theme.SURFACE, theme.SURFACE_2, theme.MUTED, ""
        if look == "active":
            border, bg, badge_bg, badge_fg, status = c, "#1f2735", c, "#ffffff", "● 진행 중"
        elif look == "done":
            badge_bg, badge_fg, status = theme.OK, "#ffffff", "완료"
        elif look == "skipped":
            status = "건너뜀"
        elif look == "error":
            border, badge_bg, badge_fg, status = theme.ERR, theme.ERR, "#ffffff", "경보"
        elif look == "aborted":
            border, status = theme.WARN, "중단"
        self.setStyleSheet(
            f"StageCard {{ background:{bg}; border:{2 if look == 'active' else 1}px solid {border};"
            f" border-radius:12px; }}")
        self.badge.setStyleSheet(f"background:{badge_bg}; color:{badge_fg}; border-radius:13px; font-weight:700;")
        sc = {"active": c, "done": theme.OK, "error": theme.ERR, "aborted": theme.WARN}.get(look, theme.MUTED)
        self.status.setStyleSheet(f"color:{sc}; font-weight:600;")
        self.status.setText(status)
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background:{theme.OK if look == 'done' else c};"
                               f" border-radius:4px; }}")
        dim = look in ("pending", "skipped")
        self.title.setStyleSheet(f"color:{theme.MUTED if dim else theme.TEXT};")
        self.detail.setStyleSheet(f"color:{theme.MUTED if dim else theme.TEXT};")


class Chip(QtWidgets.QLabel):
    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setAlignment(QtCore.Qt.AlignCenter)
        self.setMinimumWidth(72)
        self._on: bool | None = object()   # force first paint
        self.set_on(None)

    def set_on(self, on: bool | None) -> None:
        if on == self._on:
            return
        self._on = on
        if on:
            st = f"background:{theme.OK}; color:#08130d; border:1px solid {theme.OK};"
        elif on is None:
            st = f"background:transparent; color:#5d6472; border:1px dashed {theme.BORDER};"
        else:
            st = f"background:{theme.SURFACE_2}; color:{theme.MUTED}; border:1px solid {theme.BORDER};"
        self.setStyleSheet(f"QLabel {{ {st} border-radius:12px; padding:4px 10px; font-weight:600; }}")


# ====================================================================== panel
class ProcessPanel(QtWidgets.QWidget):
    command = QtCore.Signal(str)
    request = QtCore.Signal(str, dict)         # JSON protocol request (t, d), e.g. err.clear
    start_requested = QtCore.Signal(int)       # recipe index (after confirmation)
    ignite_min = QtCore.Signal(float, float)   # active recipe ignite_t1 / ignite_t2 (nan: unknown)

    def __init__(self, store: RecipeStore) -> None:
        super().__init__()
        self._store = store
        self._connected = False
        self._hw_mode = ""                   # board I/O mode (src/HwMode.h): real | nohw | sim | fault
        # live data
        self._st: int | None = None
        self._name = ""
        self._tc = [math.nan] * 4
        self._ig = ""
        self._err = 0
        self._err_hist: list[str] = []      # board error history (status err_hist_*), one line per error
        self._remain: int | None = None
        self._remain_ts = 0.0
        self._state_time: int | None = None
        # session
        self._stage = ""                     # current stage key
        self._sess_start: float | None = None
        self._sess_end: float | None = None
        self._result: str | None = None      # None (running) | "done" (a stop clears the session)
        self._last_abort = ""                # header note after a stop mid-run
        self._entry: dict[str, float] = {}
        self._dur: dict[str, float] = {}
        self._skipped: set[str] = set()
        self._alarm: set[str] = set()
        self._approx_entry = False
        self._recipe: int | None = None

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # ---------------- header ----------------
        head = theme.card()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(18, 12, 18, 12)
        hl.setSpacing(12)
        self._pill = QtWidgets.QLabel("연결 안 됨")
        self._pill.setMinimumWidth(190)
        self._pill.setAlignment(QtCore.Qt.AlignCenter)
        hl.addWidget(self._pill)
        col = QtWidgets.QVBoxLayout()
        col.setSpacing(0)
        self._title = theme.label("대기", "h1")
        self._sub = theme.label("레시피를 선택하고 운전을 시작하세요", "muted")
        col.addWidget(self._title)
        col.addWidget(self._sub)
        hl.addLayout(col, 1)
        self._kpi_labels: dict[str, QtWidgets.QLabel] = {}
        for key, title in (("elapsed", "총 경과"), ("remain", "남은 시간"), ("end", "종료 예정")):
            box = QtWidgets.QVBoxLayout()
            box.setSpacing(0)
            box.addWidget(theme.label(title, "muted"), 0, QtCore.Qt.AlignRight)
            lab = theme.label("--:--", "h2")
            lab.setStyleSheet("font-size:14pt;")
            box.addWidget(lab, 0, QtCore.Qt.AlignRight)
            self._kpi_labels[key] = lab
            hl.addLayout(box)
            hl.addSpacing(10)
        sep = QtWidgets.QFrame()
        sep.setFrameShape(QtWidgets.QFrame.VLine)
        sep.setStyleSheet(f"color:{theme.BORDER};")
        hl.addWidget(sep)
        self._combo = QtWidgets.QComboBox()
        self._combo.setMinimumWidth(170)
        for i, n in enumerate(rc.RECIPE_NAMES):
            self._combo.addItem(f"{i}  ·  {n}", i)
        self._combo.currentIndexChanged.connect(lambda _: self._refresh())
        hl.addWidget(self._combo)
        self._b_start = QtWidgets.QPushButton("▶  운전 시작")
        self._b_start.setObjectName("start")
        self._b_start.clicked.connect(self._on_start)
        self._b_stop = QtWidgets.QPushButton("■  정지")
        self._b_stop.setObjectName("stop")
        self._b_stop.clicked.connect(self._on_stop)
        self._b_skip = QtWidgets.QPushButton("⏭  단계 넘기기")
        self._b_skip.setToolTip("시험용: 현재 단계의 진행 조건(점화 안정·승온 온도·단계 시간)을 확인하지 않고\n"
                                "조건이 충족된 것처럼 다음 단계로 넘깁니다. 히터 등 발열체가 없을 때 흐름 확인용.")
        self._b_skip.clicked.connect(self._on_skip)
        hl.addWidget(self._b_start)
        hl.addWidget(self._b_skip)
        hl.addWidget(self._b_stop)
        root.addWidget(head)

        # ---------------- pipeline ----------------
        pipe = QtWidgets.QHBoxLayout()
        pipe.setSpacing(4)
        self._cards: dict[str, StageCard] = {}
        for n, (key, title, sub) in enumerate(PIPE):
            if n:
                arrow = QtWidgets.QLabel("›")
                arrow.setStyleSheet(f"color:{theme.BORDER}; font-size:26pt; font-weight:300;")
                arrow.setAlignment(QtCore.Qt.AlignCenter)
                arrow.setFixedWidth(18)
                pipe.addWidget(arrow)
            card = StageCard(n + 1, key, title, sub)
            self._cards[key] = card
            pipe.addWidget(card, 1)
        root.addLayout(pipe)

        # ---------------- outputs (placed by OperationView, left of the equipment diagram) ----------------
        # TC values are shown on the equipment diagram (ignition minimums: ignite_min).
        out_card = theme.card()
        self.output_card = out_card
        ol = QtWidgets.QVBoxLayout(out_card)
        ol.setContentsMargins(14, 10, 14, 10)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(theme.label("출력", "h2"))
        top.addStretch(1)
        self._ig_lbl = theme.label("점화기 -", "muted")
        top.addWidget(self._ig_lbl)
        ol.addLayout(top)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(6)
        self._chips: list[tuple[str, int, Chip]] = []
        for n, (label, src, idx) in enumerate(OUTPUTS):
            chip = Chip(label)
            grid.addWidget(chip, n // 3, n % 3)
            self._chips.append((src, idx, chip))
        ol.addLayout(grid)

        store.changed.connect(lambda _: self._refresh())
        store.active_changed.connect(self._on_active_changed)
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(1000)
        self._refresh()

    # ------------------------------------------------------------------ inputs
    def set_connected(self, on: bool) -> None:
        self._connected = on
        if not on:
            self._st = None
        self._refresh()

    def set_hw_mode(self, mode: str) -> None:
        self._hw_mode = mode
        self._refresh()

    def _on_active_changed(self, idx: int) -> None:
        if self._result is not None or self._sess_start is None:
            i = self._combo.findData(idx)
            if i >= 0:
                self._combo.setCurrentIndex(i)

    def update_state(self, st: Any, ts: float, name: str | None = None) -> None:
        if not isinstance(st, int):
            return
        self._name = name or ch.STATE_NAMES.get(st, str(st))
        prev = self._st
        self._st = st
        s = stage_of(st)
        if st in ch.ALARM_STATES:
            self._alarm.add(s)
        if s == self._stage and prev is not None:
            return
        old = self._stage
        self._stage = s
        if s in PROCESS:
            running = self._sess_start is not None and self._result is None
            if not running:
                self._new_session(ts, s, fresh=old in ("idle", "start", "reset", "done"))
            elif old in PROCESS and old in self._entry:
                self._dur[old] = ts - self._entry[old]
            self._entry[s] = ts
            self._approx_entry = prev is None
        elif s in ("idle", "reset") and self._sess_start is not None and self._result is None:
            if old in PROCESS and old in self._entry:
                self._dur[old] = ts - self._entry[old]
            if old == "dry" and s == "idle":
                self._result = "done"
                self._sess_end = ts
            else:
                # Stopped mid-run: back to the waiting view (no stage card keeps pointing at where
                # it stopped); only a one-line note of the last run stays in the header.
                title = dict((k, t) for k, t, _ in PIPE).get(old, old)
                self._last_abort = (f"이전 운전: {title} 단계에서 중단 "
                                    f"({fmt_dur(ts - self._sess_start)} 경과, {time.strftime('%H:%M', time.localtime(ts))})")
                self._clear_session()
        self._refresh()

    def _clear_session(self) -> None:
        self._sess_start = None
        self._sess_end = None
        self._result = None
        self._entry.clear()
        self._dur.clear()
        self._alarm.clear()
        self._skipped.clear()

    def _new_session(self, ts: float, s: str, fresh: bool) -> None:
        self._last_abort = ""
        self._sess_start = ts
        self._sess_end = None
        self._result = None
        self._entry.clear()
        self._dur.clear()
        self._alarm.clear()
        self._skipped.clear()
        order = [k for k, _, _ in PIPE]
        for k in order[: order.index(s)]:
            if fresh:
                self._skipped.add(k)         # e.g. smoke OFF: start directly at HEAT
            else:
                self._dur[k] = math.nan      # monitor attached mid-run: earlier stages unknown
        self._recipe = self._store.active if self._store.active is not None else self._combo.currentData()

    def update_status(self, d: dict[str, Any], ts: float) -> None:
        """Legacy debug status JSON."""
        self.update_state(d.get("state"), ts, str(d.get("name") or "") or None)
        t = d.get("time")
        if isinstance(t, int):
            self._state_time = t
            if self._approx_entry and self._stage in self._entry:
                # attached mid-stage: back-date the stage entry with the board's state time
                self._entry[self._stage] = ts - t
                if self._sess_start is not None and self._sess_start > ts - t:
                    self._sess_start = ts - t
                self._approx_entry = False
        r = d.get("remain")
        if isinstance(r, int):
            self._remain, self._remain_ts = r, ts
        if "ig_nm" in d:
            self._ig = str(d["ig_nm"])
        if "err_code" in d:
            self._err = int(d.get("err_code") or 0)
        if "err_hist_count" in d:
            self._err_hist = _err_hist_lines(d)
        tc = d.get("tc")
        if isinstance(tc, list):
            self._tc = [_num(x) for x in tc[:4]] + [math.nan] * (4 - len(tc[:4]))
        self._set_outputs({"relay": d.get("relay"), "fet": d.get("fet")})
        self._refresh()

    def update_in(self, v: dict[str, Any]) -> None:
        tc = v.get("tc") or []
        if tc:
            self._tc = [_num(x) for x in tc[:4]] + [math.nan] * (4 - len(tc[:4]))

    def update_out(self, v: dict[str, Any], ts: float) -> None:
        self.update_state(v.get("state"), ts)
        if v.get("ig") is not None:
            self._ig = str(v["ig"])
        if v.get("err") is not None:
            self._err = int(v["err"] or 0)
        self._set_outputs(v)

    def _set_outputs(self, src: dict[str, Any]) -> None:
        for key, idx, chip in self._chips:
            vals = src.get(key)
            if isinstance(vals, list) and idx < len(vals):
                chip.set_on(bool(vals[idx]))

    # ------------------------------------------------------------------ actions
    def _on_start(self) -> None:
        idx = int(self._combo.currentData())
        vals = self._store.get(idx)
        smoke = "" if not vals else ("\n점화(스모크) 단계부터 시작합니다." if vals.get(22) else
                                     "\n스모크 OFF → 승온 단계부터 시작합니다.")
        if self._err_hist:
            # Previous run stopped on errors: the operator acknowledges them, then the board's
            # error history is cleared so this run's errors are recorded from a clean slate.
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "이전 운전 에러 확인",
                                        f"이전 운전에서 에러가 발생해 정지된 기록이 있습니다 "
                                        f"({len(self._err_hist)}건).\n\n" + "\n".join(self._err_hist)
                                        + "\n\n원인을 확인했으면 [확인 후 시작]을 누르세요.\n"
                                          "보드의 에러 기록을 지우고 "
                                          f"'{rc.recipe_name(idx)}' 레시피로 새로 운전을 시작합니다.{smoke}",
                                        parent=self)
            ok = box.addButton("확인 후 시작", QtWidgets.QMessageBox.AcceptRole)
            box.addButton("취소", QtWidgets.QMessageBox.RejectRole)
            box.setDefaultButton(ok)
            box.exec()
            if box.clickedButton() is not ok:
                return
            self.request.emit("err.clear", {})
            self._err_hist = []
        else:
            ans = QtWidgets.QMessageBox.question(
                self, "운전 시작", f"'{rc.recipe_name(idx)}' 레시피로 운전을 시작할까요?{smoke}")
            if ans != QtWidgets.QMessageBox.Yes:
                return
        self._store.set_active(idx)
        self._recipe = idx
        self.command.emit(rc.cmd_start(idx))

    def _on_skip(self) -> None:
        keys = [k for k, _, _ in PIPE]
        titles = {k: t for k, t, _ in PIPE}
        cur = titles.get(self._stage, self._name or "현재 단계")
        i = keys.index(self._stage) if self._stage in keys else -1
        nxt = titles.get(keys[i + 1], "다음 단계") if 0 <= i < len(keys) - 1 else "다음 단계"
        ans = QtWidgets.QMessageBox.question(
            self, "단계 넘기기 (시험용)",
            f"'{cur}' 단계의 진행 조건을 확인하지 않고 '{nxt}' 단계로 넘길까요?\n\n"
            "점화 단계를 넘기면 점화기는 꺼진 채로 승온을 시작합니다.\n"
            "발열체 없이 운전 흐름을 확인할 때만 사용하세요.")
        if ans == QtWidgets.QMessageBox.Yes:
            self.request.emit("run.skip", {})

    def _on_stop(self) -> None:
        ans = QtWidgets.QMessageBox.question(
            self, "정지", "운전을 정지할까요?\n(RESET: 출력 정리 후 IDLE 로 복귀)")
        if ans == QtWidgets.QMessageBox.Yes:
            self.command.emit(ch.cmd_run(7))

    # ------------------------------------------------------------------ render
    def _recipe_vals(self) -> rc.Values | None:
        idx = self._recipe if (self._sess_start is not None) else self._combo.currentData()
        return self._store.get(idx)

    def _stage_plan(self, v: rc.Values | None) -> dict[str, tuple[str, float | None, tuple[float, float] | None]]:
        """stage -> (detail text, planned seconds, oven band)"""
        if not v:
            return {k: ("레시피 값 없음", None, None) for k in PROCESS} | {"done": ("IDLE 복귀", None, None)}

        def band(lo: int, hi: int) -> tuple[float, float]:
            return float(v.get(lo, 0)), float(v.get(hi, 0))

        return {
            "fire": (f"T1 ≥ {v.get(23)}°C · T2 ≥ {v.get(24)}°C", None, None),
            "heat": (f"오븐 ≥ {v.get(32)}°C 도달", None, (float(v.get(32, 0)), float(v.get(33, 0)))),
            "cook": (f"{v.get(32)}–{v.get(33)}°C · {v.get(31)}분", v.get(31, 0) * 60.0, band(32, 33)),
            "hold": (f"{v.get(48)}–{v.get(49)}°C · {v.get(47)}분", v.get(47, 0) * 60.0, band(48, 49)),
            "dry": (f"{v.get(42)}–{v.get(43)}°C · {v.get(41)}분", v.get(41, 0) * 60.0, band(42, 43)),
            "done": ("IDLE 복귀", None, None),
        }

    def _refresh(self) -> None:
        now = time.time()
        v = self._recipe_vals()
        plan = self._stage_plan(v)
        running = self._sess_start is not None and self._result is None
        busy = self._stage in PROCESS or self._stage in ("reset", "oil")
        self._b_start.setEnabled(self._connected and not busy and self._hw_mode != "fault")
        self._b_start.setToolTip("I/O 보드 장치 오류: Config → I/O 보드에서 확인하세요" if self._hw_mode == "fault" else "")
        self._b_stop.setEnabled(self._connected and self._st is not None and self._stage not in ("idle",))
        self._b_skip.setEnabled(self._connected and self._stage in PROCESS)
        self._combo.setEnabled(not running)

        # header
        c = STAGE_COLOR.get(self._stage, theme.IDLE)
        if not self._connected or self._st is None:
            pill, c = ("연결 안 됨" if not self._connected else "상태 수신 대기"), theme.IDLE
        else:
            pill = self._name
        if self._err:
            c = theme.ERR
        self._pill.setText(pill)
        self._pill.setStyleSheet(f"background:{c}; color:white; border-radius:16px; padding:8px 14px;"
                                 f" font-weight:700; font-size:11pt;")
        rname = rc.recipe_name(self._recipe) if self._recipe is not None else "-"
        title = dict((k, t) for k, t, _ in PIPE).get(self._stage)
        if running:
            self._title.setText(f"{title or self._stage} 단계 진행 중")
            self._sub.setText(f"레시피 {rname}  ·  {self._name}" + (f"  ·  에러 code {self._err}" if self._err else ""))
        elif self._result == "done":
            self._title.setText("공정 완료")
            self._sub.setText(f"레시피 {rname}  ·  총 {fmt_dur((self._sess_end or now) - self._sess_start)}")
        else:
            self._title.setText({"idle": "대기", "start": "초기화", "reset": "정지 처리 중",
                                 "oil": "오일 모드"}.get(self._stage, "대기"))
            self._sub.setText({"fault": "I/O 보드 장치 오류 — 운전 시작이 막혀 있습니다 (Config → I/O 보드)",
                               "nohw": "I/O 보드 없음 (시뮬레이션) — 센서 값 없이 알고리즘만 동작합니다",
                               "sim": "시뮬레이션 설정 — 실제 출력 없이 알고리즘만 동작합니다"}.get(
                self._hw_mode, "레시피를 선택하고 운전을 시작하세요")
                + (f"  ·  {self._last_abort}" if self._last_abort else ""))

        # elapsed / remaining / end
        elapsed = None
        if self._sess_start is not None:
            elapsed = (self._sess_end or now) - self._sess_start
        remain = self._estimate_remain(now, plan) if running else None
        self._kpi_labels["elapsed"].setText(fmt_dur(elapsed))
        self._kpi_labels["remain"].setText(fmt_dur(remain))
        self._kpi_labels["end"].setText(time.strftime("%H:%M", time.localtime(now + remain)) if remain else "--:--")

        # stage cards
        order = [k for k, _, _ in PIPE]
        for key in order:
            card = self._cards[key]
            detail, planned, _ = plan[key]
            card.detail.setText(detail)
            look, frac, tlabel, slabel = "pending", 0.0, "", ""
            if key == "done":
                if self._result == "done":
                    look, frac, tlabel = "done", 1.0, f"총 {fmt_dur(elapsed)}"
            elif key in self._skipped:
                look = "skipped"
            elif key == self._stage and running:
                look = "error" if key in self._alarm else "active"
                el = now - self._entry.get(key, now)
                slabel = self._name
                frac, tlabel = self._progress(key, el, planned, v)
            elif key in self._dur:
                d = self._dur[key]
                look = "error" if key in self._alarm else "done"
                frac = 1.0
                tlabel = "소요 " + (fmt_dur(d) if not math.isnan(d) else "?")
            card.set_look(look)
            card.bar.setValue(int(max(0.0, min(1.0, frac)) * 1000))
            card.time.setText(tlabel)
            card.state.setText(slabel)

        # ignition minimums (shown on the equipment diagram's TC1 / TC2 tags)
        if v:
            self.ignite_min.emit(float(v.get(23, 0)), float(v.get(24, 0)))
        else:
            self.ignite_min.emit(math.nan, math.nan)
        self._ig_lbl.setText(f"점화기 {self._ig or '-'}")

    def _progress(self, key: str, el: float, planned: float | None,
                  v: rc.Values | None) -> tuple[float, str]:
        if key == "fire" and v:
            t2 = float(v.get(24, 0)) or 1.0
            far = self._tc[1]
            frac = 0.0 if math.isnan(far) else far / t2
            return frac, f"경과 {fmt_dur(el)}  ·  T2 {0 if math.isnan(far) else far:.0f}/{t2:.0f}°C"
        if key == "heat" and v:
            tgt = float(v.get(32, 0)) or 1.0
            t = min(self._tc[2], self._tc[3])
            frac = 0.0 if math.isnan(t) else t / tgt
            return frac, f"경과 {fmt_dur(el)}  ·  {0 if math.isnan(t) else t:.0f}/{tgt:.0f}°C"
        if planned:
            return el / planned, f"{fmt_dur(el)} / {fmt_dur(planned)}"
        return 0.0, f"경과 {fmt_dur(el)}"

    def _estimate_remain(self, now: float, plan: dict) -> float | None:
        if self._remain and self._stage in ("cook", "hold", "dry"):
            return max(0.0, self._remain - (now - self._remain_ts))     # board's own figure
        order = ["cook", "hold", "dry"]
        planned = [plan[k][1] for k in order]
        if any(p is None for p in planned):
            return None
        if self._stage in order:
            i = order.index(self._stage)
            el = now - self._entry.get(self._stage, now)
            return max(0.0, planned[i] - el) + sum(planned[i + 1:])
        return sum(planned)          # fire/heat: unknown ramp time + timed stages
