"""Config → I/O 보드: hardware mode detected by the board (src/HwMode.h), device list,
setting (auto / real / sim) and runtime attach (hw.attach)."""
from __future__ import annotations

from typing import Any

from PySide6 import QtCore, QtWidgets

from ui import theme

# (json key, device, role)
DEVICES = [
    ("tca_fet", "PCF8574 0x20", "FET 출력"),
    ("tca_io", "PCF8574 0x21", "보드 ID · LED"),
    ("tca_relay", "PCF8574 0x22", "Relay 출력"),
    ("ads_48", "ADS1015 0x48", "외부 ADC 4~7"),
    ("ads_49", "ADS1015 0x49", "외부 ADC 0~3"),
    ("dac", "DAC7678 0x4C", "외부 DAC (팬·스프레이)"),
    ("max31856", "MAX31856 (SPI)", "열전대 T1~T4"),
]

# mode -> (badge text, color, description)
MODES = {
    "real": ("I/O 보드 · 실제", theme.OK, "I/O 보드의 모든 장치가 응답합니다. 실제 센서 값과 출력이 사용됩니다."),
    "nohw": ("I/O 보드 없음 · 시뮬레이션", "#7c6cf0",
             "I/O 보드 장치가 하나도 응답하지 않아 하드웨어 없이 동작 중입니다 (센서 값 없음, 출력은 내부 상태만). "
             "I/O 보드를 연결한 뒤 [I/O 보드 연결]을 누르세요."),
    "sim": ("시뮬레이션 (설정)", "#7c6cf0",
            "설정이 '시뮬레이션'이라 I/O 보드가 있어도 사용하지 않습니다. 실제 출력을 켜지 않고 알고리즘만 확인할 때 씁니다."),
    "fault": ("I/O 보드 장치 오류", theme.ERR,
              "일부 장치가 응답하지 않습니다. 고장이 가려지지 않도록 운전 시작이 막혀 있습니다. 배선을 확인한 뒤 [I/O 보드 연결]로 다시 점검하세요."),
}
SETTINGS = [("auto", "자동 (권장, 개발·시험)"), ("real", "실제 I/O 강제 (출하 장비 권장)"), ("sim", "시뮬레이션 강제")]
ATTACH_ERRORS = {
    "BUSY": "운전 중에는 연결할 수 없습니다. 정지(IDLE) 후 다시 시도하세요.",
    "HW_INCOMPLETE": "응답하지 않는 장치가 있습니다 (아래 표의 빨간 항목). 배선·전원을 확인하세요.",
    "REBOOT_REQUIRED": "보드 ID가 0이 아닙니다 (CAN SLAVE). 재부팅해야 적용됩니다.",
    "UNKNOWN_TYPE": "보드 펌웨어가 I/O 보드 감지 기능을 지원하지 않습니다. 펌웨어를 업데이트하세요.",
}


class HwPage(QtWidgets.QWidget):
    request = QtCore.Signal(str, dict)
    mode_changed = QtCore.Signal(str)        # "real" | "nohw" | "sim" | "fault" | ""

    def __init__(self) -> None:
        super().__init__()
        self._connected = False
        self._mode = ""
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        head = theme.card()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(16, 12, 16, 12)
        t = QtWidgets.QVBoxLayout()
        t.addWidget(theme.label("I/O 보드", "h1"))
        t.addWidget(theme.label("보드가 부팅할 때 I/O 보드 장치를 점검해 실제 I/O / 시뮬레이션 / 장치 오류를 자동으로 정합니다.",
                                "muted"))
        hl.addLayout(t, 1)
        self._badge = QtWidgets.QLabel("-")
        self._badge.setMinimumWidth(200)
        self._badge.setAlignment(QtCore.Qt.AlignCenter)
        hl.addWidget(self._badge)
        root.addWidget(head)

        g = QtWidgets.QGroupBox("현재 상태")
        gl = QtWidgets.QVBoxLayout(g)
        self._desc = QtWidgets.QLabel("보드에 연결하면 표시됩니다.")
        self._desc.setWordWrap(True)
        gl.addWidget(self._desc)
        self._board_id = theme.label("", "muted")
        gl.addWidget(self._board_id)
        self._table = QtWidgets.QTableWidget(len(DEVICES), 3)
        self._table.setHorizontalHeaderLabels(["장치", "역할", "응답"])
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setDefaultSectionSize(26)
        for r, (_, dev, role) in enumerate(DEVICES):
            self._table.setItem(r, 0, QtWidgets.QTableWidgetItem(dev))
            self._table.setItem(r, 1, QtWidgets.QTableWidgetItem(role))
            self._table.setItem(r, 2, QtWidgets.QTableWidgetItem("-"))
        self._table.setColumnWidth(0, 180)
        self._table.setColumnWidth(1, 220)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setFixedHeight(26 * len(DEVICES) + 34)
        gl.addWidget(self._table)
        row = QtWidgets.QHBoxLayout()
        self._b_read = QtWidgets.QPushButton("상태 조회")
        self._b_read.clicked.connect(lambda: self.request.emit("hw.get", {}))
        self._b_attach = QtWidgets.QPushButton("I/O 보드 연결 (다시 점검)")
        self._b_attach.setObjectName("primary")
        self._b_attach.setToolTip("장치를 다시 점검해 모두 응답하면 실제 I/O로 전환합니다 (운전 정지 상태에서만).")
        self._b_attach.clicked.connect(self._attach)
        row.addStretch(1)
        row.addWidget(self._b_read)
        row.addWidget(self._b_attach)
        gl.addLayout(row)
        root.addWidget(g)

        g2 = QtWidgets.QGroupBox("동작 설정 (보드에 저장, 다음 부팅부터 적용)")
        f = QtWidgets.QHBoxLayout(g2)
        self._setting = QtWidgets.QComboBox()
        for key, label in SETTINGS:
            self._setting.addItem(label, key)
        self._b_save = QtWidgets.QPushButton("저장")
        self._b_save.clicked.connect(self._save_setting)
        self._b_reboot = QtWidgets.QPushButton("재부팅")
        self._b_reboot.clicked.connect(self._reboot)
        f.addWidget(self._setting, 1)
        f.addWidget(self._b_save)
        f.addWidget(self._b_reboot)
        root.addWidget(g2)
        note = theme.label("자동: 장치가 전부 응답 → 실제 I/O, 하나도 없음 → 시뮬레이션, 일부만 응답 → 장치 오류(운전 시작 차단).\n"
                           "실제 I/O 강제: 장치가 없으면 시뮬레이션으로 넘어가지 않고 장치 오류로 멈춥니다.", "muted")
        note.setWordWrap(True)
        root.addWidget(note)

        self._msg = QtWidgets.QLabel("")
        self._msg.setWordWrap(True)
        root.addWidget(self._msg)
        root.addStretch(1)
        self._refresh_buttons()

    # ------------------------------------------------------------------ board io
    def set_connected(self, on: bool) -> None:
        self._connected = on
        if not on:
            self.set_hw({})
        self._refresh_buttons()

    def set_hw(self, hw: dict[str, Any]) -> None:
        mode = str(hw.get("mode", "")) if hw else ""
        self._mode = mode
        text, color, desc = MODES.get(mode, ("-", theme.IDLE, "보드에 연결하면 표시됩니다." if not hw else
                                             "이 펌웨어는 I/O 보드 감지 정보를 보내지 않습니다."))
        self._badge.setText(text)
        self._badge.setStyleSheet(f"background:{color}; color:white; border-radius:14px; padding:6px 12px; font-weight:700;")
        self._desc.setText(desc)
        self._board_id.setText(f"보드 ID {hw.get('board_id')}" + (" (MASTER)" if hw.get("board_id") == 0 else " (CAN SLAVE)")
                               if hw and "board_id" in hw else "")
        devs = hw.get("devices", {}) if hw else {}
        for r, (key, _, _) in enumerate(DEVICES):
            it = self._table.item(r, 2)
            if key not in devs:
                it.setText("-")
                it.setForeground(QtCore.Qt.gray)
            elif key == "max31856" and mode in ("nohw", "sim") and not devs[key]:
                it.setText("점검 안 함")
                it.setForeground(QtCore.Qt.gray)
            else:
                it.setText("응답" if devs[key] else "응답 없음")
                it.setForeground(QtCore.Qt.green if devs[key] else QtCore.Qt.red)
        if hw.get("setting"):
            i = self._setting.findData(hw["setting"])
            if i >= 0:
                self._setting.setCurrentIndex(i)
        self._refresh_buttons()
        self.mode_changed.emit(mode)

    def handle_response(self, t: str, d: dict[str, Any]) -> None:
        if not d.get("ok") and d.get("err") == "UNKNOWN_TYPE":
            self._set_msg(ATTACH_ERRORS["UNKNOWN_TYPE"], theme.ERR)
            return
        if "mode" in d:
            self.set_hw(d)
        if t == "hw.attach.r":
            if d.get("ok"):
                self._set_msg("I/O 보드 연결 완료 — 실제 I/O로 동작합니다.", theme.OK)
            else:
                err = str(d.get("err", "?"))
                self._set_msg(f"연결 실패 ({err}): {ATTACH_ERRORS.get(err, '')}", theme.ERR)
        elif t == "hw.set.r":
            self._set_msg("저장됨 — 다음 부팅부터 적용됩니다." if d.get("ok") else "저장 실패", theme.OK if d.get("ok") else theme.ERR)

    # ------------------------------------------------------------------ ui
    def _refresh_buttons(self) -> None:
        for b in (self._b_read, self._b_save, self._b_reboot):
            b.setEnabled(self._connected)
        self._b_attach.setEnabled(self._connected and self._mode in ("nohw", "sim", "fault"))

    def _set_msg(self, text: str, color: str) -> None:
        self._msg.setText(text)
        self._msg.setStyleSheet(f"color:{color};")

    def _attach(self) -> None:
        if QtWidgets.QMessageBox.question(
                self, "I/O 보드 연결",
                "I/O 보드 장치를 다시 점검하고, 모두 응답하면 실제 I/O로 전환합니다.\n"
                "전환하면 출력(릴레이·FET·DAC)이 실제로 동작합니다. 진행할까요?") != QtWidgets.QMessageBox.Yes:
            return
        self._set_msg("점검 중…", theme.ACCENT)
        self.request.emit("hw.attach", {})

    def _save_setting(self) -> None:
        self.request.emit("hw.set", {"setting": self._setting.currentData()})

    def _reboot(self) -> None:
        if QtWidgets.QMessageBox.question(self, "재부팅", "보드를 재부팅할까요? (운전 중이면 정지됩니다)") \
                == QtWidgets.QMessageBox.Yes:
            self.request.emit("sys.reboot", {})

