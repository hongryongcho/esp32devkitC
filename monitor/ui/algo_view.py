"""Config -> 알고리즘: control blocks from ignition to reset, per stage page.

For every block: what it does (text below), switch (사용), live status (동작 중 / 대기 / 사용 안 함,
from out.am / out.ae) and its thresholds (editable, saved on the board, survive a reboot).
Board side: src/AlgoConfig.h (blocks, parameters, ranges, defaults), protocol algo.get / algo.set /
algo.reset. Recipe values (ignite T1/T2, oven min/max, times) stay on the recipe page.
"""
from __future__ import annotations

from typing import Any

from PySide6 import QtCore, QtWidgets

from ui import theme

# Bit order of out.am / out.ae = Algo::Block enum (src/AlgoConfig.h). Keep in sync.
BLOCK_ORDER = ["ign_pellet", "ign_ctrl", "ign_smoke", "ign_keep", "ign_fail", "ign_overheat", "fire_timeout",
               "heat_ramp", "oven_temp", "spray", "smoke_pump", "smoke_sensor", "reset_fans", "safety"]

STAGES = [
    ("fire", "알고리즘 · 점화", "점화 (FIRE)",
     "연기 사용 레시피(smoke_enable=1)만 점화 단계를 거칩니다. 연기 미사용이면 바로 승온으로 갑니다.\n"
     "점화 온도 T1/T2, 재점화 온도는 레시피 파라미터(점화)에서 바꿉니다."),
    ("heat", "알고리즘 · 승온", "승온 (HEAT)",
     "목표 온도는 레시피 파라미터(조리)의 오븐 하한(oven_min)입니다."),
    ("cook", "알고리즘 · 조리/보온/건조", "조리 · 보온 · RAP · 건조",
     "각 단계의 온도 범위·시간, 스프레이·펌프 세기/주기는 레시피 파라미터에서 바꿉니다."),
    ("reset", "알고리즘 · 종료", "종료 (RESET → 대기)",
     "정지 버튼, 비상 정지, 운전 완료 후 출력을 정리하고 대기(IDLE)로 돌아가는 단계입니다."),
    ("safety", "알고리즘 · 공통 안전", "공통 안전",
     "대기를 뺀 모든 단계에서 동작합니다. 끌 수 없고 기준값만 바꿀 수 있습니다."),
]

# key -> (title, description). "끄면:" describes what the board does when the block is switched off.
BLOCKS: dict[str, tuple[str, str]] = {
    "ign_pellet": ("펠릿 공급",
                   "점화 단계에 들어가면 FAN AIR(FET 0)를 켜서 펠릿을 연소부로 보냅니다. "
                   "켜 두는 시간은 레시피 점화 파라미터의 펌프 ON 시간(pump_on_sec)입니다.\n"
                   "끄면: 펠릿 공급 팬을 켜지 않습니다."),
    "ign_ctrl": ("점화 제어",
                 "점화기(릴레이 IGNITOR)를 켜고, TC1(이그니터 근접) ≥ 점화 T1 그리고 TC2(이그니터 원거리) ≥ 점화 T2"
                 " ('점화 연기 확인' 사용 시 연기 센서 조건 포함)가 '점화 확인 유지 시간' 동안 계속되면 점화 완료로 보고 "
                 "점화기를 끈 뒤 승온으로 넘어갑니다. 점화 중에는 AIR PUMP를 켜고 FAN SMOKE 펌프를 점화 값으로 둡니다.\n"
                 "끄면: 점화기를 쓰지 않고 점화 단계를 건너뛰어 바로 승온으로 갑니다."),
    "ign_smoke": ("점화 연기 확인",
                  "점화 완료와 불씨 유지 판정에 '연기 센서(외부 ADC0) ≥ 기준 전압' 조건을 더합니다.\n"
                  "주의: 연기 센서가 0 V로 읽히는 동안 이 기능이 켜져 있으면 점화 완료가 되지 않습니다.\n"
                  "끄면: TC1·TC2 온도만으로 판정합니다."),
    "ign_keep": ("불씨 유지 / 보조 점화",
                 "점화 완료 뒤(승온·조리 중에도) TC1 < 재점화 T1 또는 TC2 < 재점화 T2(또는 연기 부족)가 "
                 "'저하 판정 시간' 계속되면 보조 점화로 들어가 점화기를 '보조 점화 ON / OFF' 간격으로 켭니다. "
                 "재점화 기준 × '회복 판정 비율' 이상이 '회복 판정 시간' 유지되면 회복으로 보고, '보조 점화 최대 시간'을 넘기거나 "
                 "심하게 식으면 다시 점화합니다. 온도가 급히 올랐다가 '불안정 하강 속도' 이상으로 떨어지는 패턴이 "
                 "'불안정 판정 구간' 안에 '불안정 반복 횟수'만큼 생겨도 다시 점화합니다.\n"
                 "끄면: 점화 완료 뒤에는 점화기를 다시 켜지 않습니다."),
    "ign_fail": ("점화 실패 판정",
                 "점화 중 '최대 점화 시간'을 넘기거나, TC가 재점화 기준 × '심한 저온 비율' 미만으로 '저온 지속 시간' 동안 "
                 "계속되거나, 재점화가 '재점화 재시도 한도'를 넘으면 점화기를 끄고 에러(채널 IGNITOR)를 남깁니다.\n"
                 "끄면: 이 판정을 하지 않습니다. 공통 안전의 '점화기 최대 연속 ON'은 계속 적용됩니다."),
    "ign_overheat": ("점화부 과열 감시",
                     "TC1/TC2가 점화 기준 + '과열 여유 온도' 이상이거나 '급상승 속도' 이상으로 오르면 FAN SMOKE 펌프를 250으로 "
                     "올리고, 이 상태가 '과열 지속 시간' 계속되면 에러(채널 HEATER_1)를 남깁니다.\n"
                     "끄면: 과열을 감시하지 않습니다."),
    "fire_timeout": ("점화 단계 시간 제한",
                     "점화(IGNITION / FIRING) 단계가 '점화 단계 제한 시간' 안에 끝나지 않으면 점화기를 끄고 FIRE_ALARM으로 멈춥니다.\n"
                     "끄면: 시간 제한 없이 점화 완료를 기다립니다."),
    "heat_ramp": ("승온",
                  "히터 1·2와 AIR PUMP를 켜고, 오븐 TC3(전면)과 TC4(후면)가 모두 레시피 조리 하한(oven_min) 이상이 되면 "
                  "히터를 끄고 조리로 넘어갑니다.\n"
                  "끄면: 승온 단계를 건너뛰고 바로 조리로 갑니다."),
    "oven_temp": ("오븐 온도 제어",
                  "조리 · 보온 · RAP · 건조 단계에서 TC3(오븐 전면)이 단계 하한보다 낮으면 히터 1·2 ON, 상한보다 높으면 OFF, "
                  "그 사이에서는 (하한+상한)/2 ± '온도 불감대'를 기준으로 ON/OFF 합니다. 단계 시간이 끝나면 다음 단계로 넘어갑니다.\n"
                  "끄면: 이 단계들에서 히터를 켜지 않습니다 (단계 시간 진행은 그대로)."),
    "spray": ("스프레이",
              "조리 진행 중 레시피 스프레이 시간·세기(spray_time_sec, spray_power)로 과일주스 펌프(LIQ PUMP)와 DAC를 "
              "주기적으로 동작합니다.\n"
              "끄면: 스프레이하지 않습니다."),
    "smoke_pump": ("FAN SMOKE 펌프",
                   "외부 DAC1 값으로 펌프 세기를 정합니다. 점화 · 승온은 '점화/승온 펌프 값', 조리 · RAP · 건조는 "
                   "레시피 펌프 세기(pump_power %)를 pump_on_sec 동안, 0 을 pump_off_sec 동안 반복해 연기를 일정하게 유지합니다.\n"
                   "끄면: 펌프를 0 으로 둡니다."),
    "smoke_sensor": ("연기 센서 개입",
                     "조리 · RAP · 건조 중 연기 센서(외부 ADC0)가 '높음 기준' 이상이면 펌프 주기의 OFF 구간에도 펌프를 "
                     "pump_power % 로 유지하고, '해제 기준' 이하로 내려가면 다시 주기대로 돌립니다.\n"
                     "끄면(기본): 센서 값과 상관없이 시간 주기로만 제어합니다. 센서가 오동작할 때는 꺼 두세요."),
    "reset_fans": ("정지 후 배기",
                   "정리(RESET_CLEANUP) 단계에서 가스 센서 MQ2/MQ7(외부 ADC1·2)이 기준 초과면 FAN AIR(FET 0), "
                   "MQ135(외부 ADC3)가 기준 초과면 FET 1 팬을 켭니다. 두 센서가 모두 기준 이하로 '팬 꺼짐 유지 시간' 계속되면 "
                   "팬을 끄고 대기로 갑니다. 정리 시작 때 모든 출력은 먼저 꺼집니다.\n"
                   "끄면: 팬 없이 바로 대기로 갑니다."),
    "safety": ("공통 안전 감시",
               "TC 최대 온도 초과, 연기 센서 최대 전압 초과, 점화기 연속 ON 시간 초과, 센서 갱신 끊김을 감시해 하나라도 걸리면 "
               "모든 출력을 끄고 에러를 남긴 뒤 RESET으로 갑니다. 끌 수 없습니다."),
}

PARAM_LABELS = {
    "ign_confirm_s": "점화 확인 유지 시간", "ign_smoke_v": "점화 연기 기준 전압",
    "keep_drop_s": "저하 판정 시간", "keep_recov_s": "회복 판정 시간", "keep_recov_pct": "회복 판정 비율 (재점화 기준 대비)",
    "asst_on_s": "보조 점화 ON", "asst_off_s": "보조 점화 OFF", "asst_max_s": "보조 점화 최대 시간",
    "unst_fall_cps": "불안정 하강 속도", "unst_win_s": "불안정 판정 구간", "unst_count": "불안정 반복 횟수",
    "fail_max_s": "최대 점화 시간", "fail_cold_s": "저온 지속 시간", "fail_cold_pct": "심한 저온 비율 (재점화 기준 대비)",
    "fail_retry": "재점화 재시도 한도",
    "ovh_margin_c": "과열 여유 온도 (점화 기준 +)", "ovh_rise_cps": "급상승 속도", "ovh_persist_s": "과열 지속 시간",
    "fire_tmo_s": "점화 단계 제한 시간",
    "oven_db_c": "온도 불감대 (중심값 ±)",
    "fire_pump_dac": "점화/승온 펌프 값",
    "smk_on_v": "높음 기준", "smk_off_v": "해제 기준",
    "rst_mq27_v": "MQ2/MQ7 기준", "rst_mq135_v": "MQ135 기준", "rst_hold_s": "팬 꺼짐 유지 시간",
    "sf_tc_max_c": "TC 최대 온도", "sf_smoke_max_v": "연기 센서 최대 전압", "sf_ign_on_s": "점화기 최대 연속 ON",
    "sf_stale_s": "센서 갱신 끊김 허용",
}


def _decimals(vals: list[float], unit: str) -> int:
    if all(float(v).is_integer() for v in vals):
        return 0
    return 2 if unit == "V" else 1


class _BlockCard(QtWidgets.QFrame):
    changed = QtCore.Signal()

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key
        self.setObjectName("card")
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        head = QtWidgets.QHBoxLayout()
        title, desc = BLOCKS.get(key, (key, ""))
        t = QtWidgets.QLabel(title)
        t.setStyleSheet("font-weight:700; font-size:11pt;")
        head.addWidget(t)
        self.status = QtWidgets.QLabel("")
        head.addWidget(self.status)
        head.addStretch(1)
        self.enable = QtWidgets.QCheckBox("사용")
        self.enable.toggled.connect(self._on_change)
        head.addWidget(self.enable)
        lay.addLayout(head)
        d = QtWidgets.QLabel(desc)
        d.setWordWrap(True)
        d.setStyleSheet(f"color:{theme.MUTED};")
        lay.addWidget(d)
        self.grid = QtWidgets.QGridLayout()
        self.grid.setHorizontalSpacing(12)
        lay.addLayout(self.grid)
        self.spins: dict[str, QtWidgets.QDoubleSpinBox] = {}
        self.board_vals: dict[str, float] = {}
        self.board_en: bool | None = None
        self.can_off = True
        self._enabled = None
        self._active = None
        self._loading = False

    def load(self, b: dict[str, Any]) -> None:
        self._loading = True
        self.can_off = bool(b.get("off", True))
        self.board_en = bool(b.get("en"))
        self.enable.setChecked(self.board_en)
        self.enable.setEnabled(self.can_off)
        if not self.can_off:
            self.enable.setText("항상 사용")
        for row in b.get("p") or []:
            key, val, dflt, lo, hi, unit = row
            sp = self.spins.get(key)
            if sp is None:
                r = len(self.spins)
                sp = QtWidgets.QDoubleSpinBox()
                sp.setDecimals(_decimals([dflt, lo, hi], unit))
                sp.setRange(float(lo), float(hi))
                sp.setSingleStep(10 ** -sp.decimals() if sp.decimals() else 1)
                sp.setSuffix(f" {unit}")
                sp.setMinimumWidth(110)
                sp.valueChanged.connect(self._on_change)
                self.grid.addWidget(QtWidgets.QLabel(PARAM_LABELS.get(key, key)), r, 0)
                self.grid.addWidget(sp, r, 1)
                hint = theme.label(f"기본 {dflt:g} · 범위 {lo:g}~{hi:g}", "muted")
                self.grid.addWidget(hint, r, 2)
                self.grid.setColumnStretch(3, 1)
                self.spins[key] = sp
            sp.setValue(float(val))
            self.board_vals[key] = float(val)
        self._loading = False
        self._mark_changes()
        self.set_live(self.board_en, self._active)

    def _on_change(self, *_: Any) -> None:
        if not self._loading:
            self._mark_changes()
            self.changed.emit()

    def _mark_changes(self) -> None:
        for key, sp in self.spins.items():
            dirty = abs(sp.value() - self.board_vals.get(key, sp.value())) > 1e-6
            sp.setStyleSheet(f"border:1px solid {theme.WARN};" if dirty else "")
        dirty_en = self.board_en is not None and self.enable.isChecked() != self.board_en
        self.enable.setStyleSheet(f"color:{theme.WARN};" if dirty_en else "")

    def edits(self) -> tuple[dict[str, bool], dict[str, float]]:
        en = {}
        if self.board_en is not None and self.enable.isChecked() != self.board_en:
            en[self.key] = self.enable.isChecked()
        p = {k: round(sp.value(), sp.decimals()) for k, sp in self.spins.items()
             if abs(sp.value() - self.board_vals.get(k, sp.value())) > 1e-6}
        return en, p

    def set_live(self, enabled: bool | None, active: bool | None) -> None:
        self._enabled, self._active = enabled, active
        if enabled is None:
            text, color = "", theme.MUTED
        elif not enabled:
            text, color = "○ 사용 안 함", theme.MUTED
        elif active:
            text, color = "● 동작 중", theme.OK
        else:
            text, color = "◌ 대기 (현재 단계에서 동작 안 함)", theme.MUTED
        self.status.setText(text)
        self.status.setStyleSheet(f"color:{color}; font-weight:700;")


class AlgoPage(QtWidgets.QWidget):
    request = QtCore.Signal(str, dict)

    def __init__(self, stage: str, heading: str, note: str) -> None:
        super().__init__()
        self.stage = stage
        self._connected = False
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        head = theme.card()
        hl = QtWidgets.QVBoxLayout(head)
        hl.setContentsMargins(16, 12, 16, 12)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(theme.label(f"알고리즘 · {heading}", "h1"))
        top.addStretch(1)
        self._b_read = QtWidgets.QPushButton("읽기")
        self._b_read.clicked.connect(self.read)
        self._b_reset = QtWidgets.QPushButton("이 단계 기본값")
        self._b_reset.clicked.connect(self._reset)
        self._b_apply = QtWidgets.QPushButton("적용 · 저장")
        self._b_apply.setObjectName("primary")
        self._b_apply.clicked.connect(self._apply)
        for b in (self._b_read, self._b_reset, self._b_apply):
            top.addWidget(b)
        hl.addLayout(top)
        n = theme.label(note + "\n바꾼 값은 보드에 저장되어 재부팅 후에도 유지됩니다. 상태 표시는 출력 스트림(1초)으로 갱신됩니다.",
                        "muted")
        n.setWordWrap(True)
        hl.addWidget(n)
        self._msg = QtWidgets.QLabel("")
        self._msg.setWordWrap(True)
        hl.addWidget(self._msg)
        root.addWidget(head)

        body = QtWidgets.QWidget()
        self._list = QtWidgets.QVBoxLayout(body)
        self._list.setContentsMargins(0, 8, 0, 0)
        self._list.setSpacing(8)
        self._list.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        self._cards: dict[str, _BlockCard] = {}
        self._refresh_buttons()

    # ------------------------------------------------------------------ board io
    def set_connected(self, on: bool) -> None:
        self._connected = on
        self._refresh_buttons()
        if not on:
            for c in self._cards.values():
                c.set_live(None, None)

    def read(self) -> None:
        if self._connected:
            self.request.emit("algo.get", {"stage": self.stage})

    def _apply(self) -> None:
        en: dict[str, bool] = {}
        p: dict[str, float] = {}
        for c in self._cards.values():
            e, v = c.edits()
            en.update(e)
            p.update(v)
        if not en and not p:
            self._set_msg("바뀐 값이 없습니다.", theme.MUTED)
            return
        off = [BLOCKS.get(k, (k,))[0] for k, v in en.items() if not v]
        if off:
            ans = QtWidgets.QMessageBox.question(
                self, "알고리즘 끄기", "다음 기능을 끕니다:\n  · " + "\n  · ".join(off) +
                "\n\n해당 제어를 보드가 하지 않게 됩니다. 계속할까요?")
            if ans != QtWidgets.QMessageBox.Yes:
                return
        self.request.emit("algo.set", {"stage": self.stage, "en": en, "p": p})

    def _reset(self) -> None:
        ans = QtWidgets.QMessageBox.question(self, "기본값", "이 단계의 사용 여부와 기준값을 모두 기본값으로 되돌려 저장할까요?")
        if ans == QtWidgets.QMessageBox.Yes:
            self.request.emit("algo.reset", {"stage": self.stage})

    def handle_response(self, t: str, d: dict[str, Any]) -> None:
        if not d.get("ok"):
            err = str(d.get("err", "?"))
            text = {"UNKNOWN_TYPE": "보드 펌웨어가 지원하지 않습니다 (F/W 업데이트 필요)",
                    "OUT_OF_RANGE": f"범위를 벗어난 값: {d.get('field', '')}",
                    "BAD_ARG": f"잘못된 항목: {d.get('field', '')}"}.get(err, f"실패: {err}")
            self._set_msg(text, theme.ERR)
            return
        for b in d.get("blocks") or []:
            key = str(b.get("k"))
            card = self._cards.get(key)
            if card is None:
                card = _BlockCard(key)
                self._list.insertWidget(self._list.count() - 1, card)
                self._cards[key] = card
            card.load(b)
            card.set_live(bool(b.get("en")), bool(b.get("act")))
        if t == "algo.set.r":
            self._set_msg("저장됨 — 재부팅 후에도 유지됩니다.", theme.OK)
        elif t == "algo.reset.r":
            self._set_msg("기본값으로 되돌려 저장했습니다.", theme.OK)
        else:
            self._set_msg("", theme.MUTED)

    def set_live(self, enabled_mask: Any, active_mask: Any) -> None:
        """out.ae / out.am (None: firmware without algorithm settings)."""
        if not isinstance(enabled_mask, int) or not isinstance(active_mask, int):
            return
        for key, card in self._cards.items():
            if key in BLOCK_ORDER:
                bit = 1 << BLOCK_ORDER.index(key)
                card.set_live(bool(enabled_mask & bit), bool(active_mask & bit))

    # ------------------------------------------------------------------ ui
    def _refresh_buttons(self) -> None:
        for b in (self._b_read, self._b_reset, self._b_apply):
            b.setEnabled(self._connected)

    def _set_msg(self, text: str, color: str) -> None:
        self._msg.setText(text)
        self._msg.setStyleSheet(f"color:{color};")
