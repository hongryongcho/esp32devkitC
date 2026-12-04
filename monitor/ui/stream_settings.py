"""Stream on/off and publish-rate settings for the JSON Lines protocol (in/out/legacy status)."""
from __future__ import annotations

from typing import Any

from PySide6 import QtCore, QtWidgets

from ui import theme


class StreamSettings(QtWidgets.QWidget):
    request = QtCore.Signal(str, dict)        # protocol request: t, d

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(theme.label("통신 / 스트림", "h1"))
        root.addWidget(theme.label("보드가 PC로 보내는 데이터 스트림과 발행 주기를 설정합니다.", "muted"))

        g = QtWidgets.QGroupBox("스트림")
        grid = QtWidgets.QGridLayout(g)
        self._cb_in = QtWidgets.QCheckBox("입력 in  (TC·NTC·ADC·GPI)")
        self._cb_out = QtWidgets.QCheckBox("출력 out  (state·Relay·FET·DAC)")
        self._cb_status = QtWidgets.QCheckBox("상세 상태  (기존 디버그 JSON, 1초 고정)")
        for cb in (self._cb_in, self._cb_out, self._cb_status):
            cb.clicked.connect(self._on_stream_clicked)
        grid.addWidget(self._cb_in, 0, 0)
        grid.addWidget(self._cb_out, 1, 0)
        grid.addWidget(self._cb_status, 2, 0)
        root.addWidget(g)

        g2 = QtWidgets.QGroupBox("발행 주기")
        form = QtWidgets.QGridLayout(g2)
        self._sp_in = QtWidgets.QSpinBox()
        self._sp_in.setRange(100, 60000)
        self._sp_in.setSingleStep(50)
        self._sp_in.setSuffix(" ms")
        self._sp_in.setValue(333)
        self._sp_out = QtWidgets.QSpinBox()
        self._sp_out.setRange(200, 60000)
        self._sp_out.setSingleStep(100)
        self._sp_out.setSuffix(" ms")
        self._sp_out.setValue(1000)
        form.addWidget(QtWidgets.QLabel("입력 주기"), 0, 0)
        form.addWidget(self._sp_in, 0, 1)
        form.addWidget(QtWidgets.QLabel("출력 주기"), 1, 0)
        form.addWidget(self._sp_out, 1, 1)
        self._cb_save = QtWidgets.QCheckBox("보드에 저장 (재부팅 후 유지)")
        form.addWidget(self._cb_save, 2, 0, 1, 2)
        row = QtWidgets.QHBoxLayout()
        b_read = QtWidgets.QPushButton("현재 주기 조회")
        b_read.clicked.connect(lambda: self.request.emit("cfg.rate.get", {}))
        b_apply = QtWidgets.QPushButton("주기 적용")
        b_apply.setObjectName("primary")
        b_apply.clicked.connect(self._on_apply_rate)
        row.addStretch(1)
        row.addWidget(b_read)
        row.addWidget(b_apply)
        form.addLayout(row, 3, 0, 1, 2)
        form.setColumnStretch(2, 1)
        root.addWidget(g2)

        g3 = QtWidgets.QGroupBox("링크 정보")
        v = QtWidgets.QVBoxLayout(g3)
        self._lbl_proto = QtWidgets.QLabel("프로토콜: 확인 전")
        self._lbl_stats = theme.label("", "muted")
        v.addWidget(self._lbl_proto)
        v.addWidget(self._lbl_stats)
        root.addWidget(g3)
        root.addStretch(1)

    def _on_stream_clicked(self) -> None:
        self.request.emit("stream", {"in": self._cb_in.isChecked(), "out": self._cb_out.isChecked(),
                                     "status": self._cb_status.isChecked()})

    def _on_apply_rate(self) -> None:
        self.request.emit("cfg.rate.set", {"in_ms": self._sp_in.value(), "out_ms": self._sp_out.value(),
                                           "save": self._cb_save.isChecked()})

    def set_streams(self, d: dict[str, Any]) -> None:
        for cb, key in ((self._cb_in, "in"), (self._cb_out, "out"), (self._cb_status, "status")):
            if key in d:
                cb.setChecked(bool(d[key]))

    def set_rates(self, d: dict[str, Any]) -> None:
        if "in_ms" in d:
            self._sp_in.setValue(int(d["in_ms"]))
        if "out_ms" in d:
            self._sp_out.setValue(int(d["out_ms"]))

    def set_proto_info(self, text: str) -> None:
        self._lbl_proto.setText(text)

    def set_stats(self, text: str) -> None:
        self._lbl_stats.setText(text)
