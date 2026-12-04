"""MQTT tab: this PC connects to the broker directly (independent of the board).

Use it to check the broker from the monitor (like MQTTX) and to watch what the board publishes
(BAGO/<mode><no>/Status) or send Cmd-topic commands.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

from PySide6 import QtCore, QtGui, QtWidgets

from core.mqtt_link import PAHO_ERROR, MqttLink, MqttSettings, default_client_id
from ui import theme
from ui.network_view import MQTT_DEFAULTS, TRANSPORTS, VERSIONS

MAX_ROWS = 1000
STATE_STYLE = {
    "disconnected": ("연결 안 됨", theme.IDLE),
    "connecting": ("연결 중…", theme.WARN),
    "connected": ("연결됨", theme.OK),
    "error": ("연결 실패 · 재시도 중", theme.ERR),
    "refused": ("브로커가 거부", theme.ERR),
}


class MqttView(QtWidgets.QWidget):
    def __init__(self, board_values: Callable[[], dict[str, Any]]) -> None:
        super().__init__()
        self._board_values = board_values
        self._link = MqttLink()
        self._settings = QtCore.QSettings("BOPDrv", "Monitor")
        self._state = "disconnected"
        self._count = 0

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # ---------------- header ----------------
        head = theme.card()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(16, 12, 16, 12)
        t = QtWidgets.QVBoxLayout()
        t.addWidget(theme.label("MQTT  (PC → 브로커)", "h1"))
        t.addWidget(theme.label("보드와 상관없이 이 PC가 브로커에 직접 접속합니다. 브로커 확인, 보드 Status 수신, "
                                "Cmd 명령 발행에 사용합니다.\n툴바의 [접속: MQTT] 장비 접속도 여기 '접속 설정'의 브로커를 "
                                "사용합니다.", "muted"))
        hl.addLayout(t, 1)
        self._pill = QtWidgets.QLabel()
        self._pill.setMinimumWidth(170)
        self._pill.setAlignment(QtCore.Qt.AlignCenter)
        hl.addWidget(self._pill)
        self._b_conn = QtWidgets.QPushButton("연결")
        self._b_conn.setObjectName("primary")
        self._b_conn.setMinimumWidth(110)
        self._b_conn.clicked.connect(self._toggle)
        hl.addWidget(self._b_conn)
        root.addWidget(head)

        split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        split.setChildrenCollapsible(False)
        root.addWidget(split, 1)

        # ---------------- left: settings + diagnostics ----------------
        left = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        g = QtWidgets.QGroupBox("접속 설정")
        f = QtWidgets.QFormLayout(g)
        f.setLabelAlignment(QtCore.Qt.AlignRight)
        self._tr = QtWidgets.QComboBox()
        for key, (label, _, _) in TRANSPORTS.items():
            self._tr.addItem(label, key)
        self._prev_tr = "wss"
        self._tr.currentIndexChanged.connect(self._on_transport)
        self._host = QtWidgets.QLineEdit()
        self._port = QtWidgets.QSpinBox()
        self._port.setRange(1, 65535)
        self._path = QtWidgets.QLineEdit()
        self._ver = QtWidgets.QComboBox()
        for v in VERSIONS:
            self._ver.addItem(v, v)
        self._user = QtWidgets.QLineEdit()
        self._user.setPlaceholderText("비워두면 인증 없음")
        self._pass = QtWidgets.QLineEdit()
        self._pass.setEchoMode(QtWidgets.QLineEdit.Password)
        self._save_pass = QtWidgets.QCheckBox("비밀번호 저장 (PC에 평문 저장)")
        self._save_pass.setToolTip("장비 접속(툴바 MQTT)은 이 설정으로 브로커에 접속합니다.\n"
                                   "인증이 필요한 브로커라면 저장해 두어야 재시작 후에도 바로 접속됩니다.")
        self._cid = QtWidgets.QLineEdit()
        b_cid = QtWidgets.QPushButton("새 ID")
        b_cid.clicked.connect(lambda: self._cid.setText(default_client_id()))
        cid_row = QtWidgets.QHBoxLayout()
        cid_row.addWidget(self._cid, 1)
        cid_row.addWidget(b_cid)
        f.addRow("프로토콜", self._tr)
        f.addRow("브로커 주소", self._host)
        f.addRow("포트", self._port)
        f.addRow("WebSocket 경로", self._path)
        f.addRow("MQTT 버전", self._ver)
        f.addRow("사용자 ID", self._user)
        f.addRow("비밀번호", self._pass)
        f.addRow("", self._save_pass)
        f.addRow("Client ID", cid_row)
        self._url = theme.label("", "muted")
        self._url.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        f.addRow("접속 URL", self._url)
        row = QtWidgets.QHBoxLayout()
        b_def = QtWidgets.QPushButton("기본값")
        b_def.setToolTip("wss://mqtt.batagota.com:443/mqtt-ws, MQTT 3.1.1, 인증 없음")
        b_def.clicked.connect(lambda: self._fill(MQTT_DEFAULTS))
        b_board = QtWidgets.QPushButton("보드 설정 가져오기")
        b_board.setToolTip("Config → WiFi / MQTT 화면의 브로커 설정을 복사합니다")
        b_board.clicked.connect(self._from_board)
        row.addWidget(b_def)
        row.addWidget(b_board)
        row.addStretch(1)
        f.addRow("", row)
        for w in (self._host, self._path, self._user, self._cid):
            w.textChanged.connect(self._refresh_url)
        self._port.valueChanged.connect(self._refresh_url)
        ll.addWidget(g)

        g2 = QtWidgets.QGroupBox("진단 로그")
        l2 = QtWidgets.QVBoxLayout(g2)
        self._log = QtWidgets.QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(500)
        self._log.setFont(QtGui.QFont("Consolas", 9))
        l2.addWidget(self._log)
        ll.addWidget(g2, 1)
        left.setMinimumWidth(380)
        split.addWidget(left)

        # ---------------- right: subscribe / messages / publish ----------------
        right = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        g3 = QtWidgets.QGroupBox("구독 / 수신 메시지")
        l3 = QtWidgets.QVBoxLayout(g3)
        srow = QtWidgets.QHBoxLayout()
        self._sub = QtWidgets.QLineEdit("BAGO/#")
        self._sub.returnPressed.connect(self._subscribe)
        b_sub = QtWidgets.QPushButton("구독")
        b_sub.clicked.connect(self._subscribe)
        b_unsub = QtWidgets.QPushButton("구독 모두 해제")
        b_unsub.clicked.connect(self._unsubscribe)
        self._pause = QtWidgets.QCheckBox("일시정지")
        b_clear = QtWidgets.QPushButton("지우기")
        b_clear.clicked.connect(self._clear)
        self._subs_lbl = theme.label("", "muted")
        srow.addWidget(QtWidgets.QLabel("토픽"))
        srow.addWidget(self._sub, 1)
        for w in (b_sub, b_unsub, self._pause, b_clear):
            srow.addWidget(w)
        l3.addLayout(srow)
        l3.addWidget(self._subs_lbl)
        self._table = QtWidgets.QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["시각", "토픽", "크기", "내용"])
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(22)
        self._table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(True)
        self._table.setColumnWidth(0, 95)
        self._table.setColumnWidth(1, 220)
        self._table.setColumnWidth(2, 60)
        self._table.itemSelectionChanged.connect(self._show_detail)
        self._detail = QtWidgets.QPlainTextEdit()
        self._detail.setReadOnly(True)
        self._detail.setFont(QtGui.QFont("Consolas", 9))
        vs = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        vs.addWidget(self._table)
        vs.addWidget(self._detail)
        vs.setStretchFactor(0, 3)
        vs.setStretchFactor(1, 1)
        l3.addWidget(vs, 1)
        rl.addWidget(g3, 1)

        g4 = QtWidgets.QGroupBox("발행")
        l4 = QtWidgets.QGridLayout(g4)
        self._pub_topic = QtWidgets.QLineEdit()
        self._pub_topic.setPlaceholderText("예: BAGO/M2/Cmd")
        self._pub_payload = QtWidgets.QLineEdit()
        self._pub_payload.setPlaceholderText('예: {"run":[2,0,0]}')
        self._pub_payload.returnPressed.connect(self._publish)
        self._retain = QtWidgets.QCheckBox("retain")
        b_pub = QtWidgets.QPushButton("발행")
        b_pub.clicked.connect(self._publish)
        l4.addWidget(QtWidgets.QLabel("토픽"), 0, 0)
        l4.addWidget(self._pub_topic, 0, 1, 1, 3)
        l4.addWidget(QtWidgets.QLabel("내용"), 1, 0)
        l4.addWidget(self._pub_payload, 1, 1)
        l4.addWidget(self._retain, 1, 2)
        l4.addWidget(b_pub, 1, 3)
        l4.setColumnStretch(1, 1)
        rl.addWidget(g4)
        split.addWidget(right)
        split.setStretchFactor(1, 1)

        self._load_settings()
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._drain)
        self._timer.start(100)
        self._set_state("disconnected")
        if not self._link.available:
            self._append_log(f"paho-mqtt 없음 → monitor 폴더에서 '.venv\\Scripts\\pip install -r requirements.txt' 실행 ({PAHO_ERROR})")
            self._b_conn.setEnabled(False)

    # ------------------------------------------------------------------ settings
    def _current(self) -> MqttSettings:
        return MqttSettings(host=self._host.text().strip(), port=self._port.value(),
                            transport=self._tr.currentData(), path=self._path.text().strip(),
                            version=self._ver.currentData(), username=self._user.text().strip(),
                            password=self._pass.text(), client_id=self._cid.text().strip())

    def _fill(self, v: dict[str, Any]) -> None:
        self._tr.blockSignals(True)
        i = self._tr.findData(v.get("mqtt_transport", "wss"))
        self._tr.setCurrentIndex(max(i, 0))
        self._tr.blockSignals(False)
        self._prev_tr = self._tr.currentData()
        self._host.setText(str(v.get("mqtt_server", "")))
        self._port.setValue(int(v.get("mqtt_port") or TRANSPORTS[self._prev_tr][2]))
        self._path.setText(str(v.get("mqtt_path", "")))
        j = self._ver.findData(v.get("mqtt_version", "3.1.1"))
        self._ver.setCurrentIndex(max(j, 0))
        self._user.setText(str(v.get("mqtt_user", "")))
        self._pass.setText(str(v.get("mqtt_pass", "")))
        self._refresh_url()

    def _from_board(self) -> None:
        v = self._board_values() or {}
        if not v.get("mqtt_server"):
            self._append_log("Config → WiFi / MQTT 에 브로커 설정이 없습니다 (보드 연결 후 읽기)")
            return
        self._fill(v)
        mode, no = v.get("mqtt_mode", "M"), v.get("mqtt_dev_no", 0)
        self._sub.setText(f"BAGO/{mode}{no}/#")
        self._pub_topic.setText(v.get("cmd_topic") or f"BAGO/{mode}{no}/Cmd")
        self._append_log(f"보드 설정을 가져왔습니다: {self._current().url()}")

    def _on_transport(self, *_: Any) -> None:
        new = self._tr.currentData()
        if self._port.value() == TRANSPORTS[self._prev_tr][2]:
            self._port.setValue(TRANSPORTS[new][2])
        self._prev_tr = new
        self._refresh_url()

    def _refresh_url(self, *_: Any) -> None:
        s = self._current()
        self._url.setText(s.url())
        self._path.setEnabled(s.transport in ("ws", "wss"))

    def _load_settings(self) -> None:
        st = self._settings
        saved = {k: st.value(f"mqtt/{k}") for k in ("mqtt_transport", "mqtt_server", "mqtt_port", "mqtt_path",
                                                   "mqtt_version", "mqtt_user")}
        if saved["mqtt_server"]:
            self._fill({**MQTT_DEFAULTS, **{k: v for k, v in saved.items() if v is not None}})
        else:
            self._fill(MQTT_DEFAULTS)
        self._cid.setText(st.value("mqtt/client_id") or default_client_id())
        self._sub.setText(st.value("mqtt/sub") or "BAGO/#")
        self._pub_topic.setText(st.value("mqtt/pub_topic") or "")
        save_pass = str(st.value("mqtt/save_pass", "false")).lower() == "true"
        self._save_pass.setChecked(save_pass)
        if save_pass:
            self._pass.setText(st.value("mqtt/mqtt_pass") or "")

    def _save_settings(self) -> None:
        s = self._current()
        st = self._settings
        for k, v in (("mqtt_transport", s.transport), ("mqtt_server", s.host), ("mqtt_port", s.port),
                     ("mqtt_path", s.path), ("mqtt_version", s.version), ("mqtt_user", s.username),
                     ("client_id", s.client_id), ("sub", self._sub.text()), ("pub_topic", self._pub_topic.text())):
            st.setValue(f"mqtt/{k}", v)
        st.setValue("mqtt/save_pass", self._save_pass.isChecked())
        if self._save_pass.isChecked():
            st.setValue("mqtt/mqtt_pass", s.password)
        else:
            st.remove("mqtt/mqtt_pass")

    # ------------------------------------------------------------------ used by the main window
    def broker_settings(self) -> MqttSettings:
        """Broker for a board session over MQTT (toolbar). Own client id: the broker drops an
        older connection that uses the same id, so this tab's test connection keeps working."""
        self._save_settings()
        s = self._current()
        s.client_id = default_client_id()
        return s

    def broker_url(self) -> str:
        return self._current().url()

    # ------------------------------------------------------------------ actions
    def _toggle(self) -> None:
        if self._state in ("connected", "connecting", "error", "refused"):
            self._link.disconnect()
            return
        s = self._current()
        if not s.host:
            self._append_log("브로커 주소를 입력하세요")
            return
        if not s.client_id:
            self._cid.setText(default_client_id())
            s = self._current()
        self._save_settings()
        if self._sub.text().strip():
            self._link.subscribe(self._sub.text().strip())
        self._link.connect(s)

    def _subscribe(self) -> None:
        t = self._sub.text().strip()
        if t:
            self._link.subscribe(t)
            self._append_log(f"구독 요청: {t}" + ("" if self._link.connected else " (연결 후 적용)"))
            self._update_subs()

    def _unsubscribe(self) -> None:
        self._link.unsubscribe_all()
        self._append_log("구독 모두 해제")
        self._update_subs()

    def _update_subs(self) -> None:
        subs = sorted(self._link._subs)
        self._subs_lbl.setText("구독 중: " + (", ".join(subs) if subs else "-") + f"   ·   수신 {self._count}건")

    def _publish(self) -> None:
        topic, payload = self._pub_topic.text().strip(), self._pub_payload.text()
        if not topic:
            self._append_log("발행할 토픽을 입력하세요")
            return
        ok = self._link.publish(topic, payload, self._retain.isChecked())
        self._append_log(f"발행 {'OK' if ok else '실패 (연결 안 됨)'}: {topic}  {payload}")
        self._save_settings()

    def _clear(self) -> None:
        self._table.setRowCount(0)
        self._detail.clear()
        self._count = 0
        self._update_subs()

    # ------------------------------------------------------------------ events
    def _append_log(self, text: str) -> None:
        self._log.appendPlainText(time.strftime("%H:%M:%S ") + text)

    def _set_state(self, state: str) -> None:
        self._state = state
        text, color = STATE_STYLE.get(state, (state, theme.IDLE))
        self._pill.setText(text)
        self._pill.setStyleSheet(f"background:{color}; color:white; border-radius:14px; padding:6px 12px;"
                                 f" font-weight:700;")
        busy = state in ("connected", "connecting", "error", "refused")
        self._b_conn.setText("연결 해제" if busy else "연결")
        self._b_conn.setObjectName("" if busy else "primary")
        theme.repolish(self._b_conn)
        self._update_subs()

    def _drain(self) -> None:
        q = self._link.events
        for _ in range(300):
            try:
                ev = q.get_nowait()
            except Exception:
                return
            if ev.kind == "state":
                self._set_state(ev.text)
            elif ev.kind == "log":
                self._append_log(ev.text)
            elif ev.kind == "message":
                self._count += 1
                if not self._pause.isChecked():
                    self._add_row(ev.ts, ev.topic, ev.payload)
                self._update_subs()

    def _add_row(self, ts: float, topic: str, payload: bytes) -> None:
        text = payload.decode("utf-8", errors="replace")
        if self._table.rowCount() >= MAX_ROWS:
            self._table.removeRow(0)
        r = self._table.rowCount()
        self._table.insertRow(r)
        stamp = time.strftime("%H:%M:%S", time.localtime(ts)) + f".{int(ts % 1 * 1000):03d}"
        for c, v in enumerate((stamp, topic, str(len(payload)), text.replace("\n", " ")[:300])):
            it = QtWidgets.QTableWidgetItem(v)
            if c == 3:
                it.setData(QtCore.Qt.UserRole, text)
            self._table.setItem(r, c, it)
        sb = self._table.verticalScrollBar()
        if sb.value() >= sb.maximum() - 3:
            self._table.scrollToBottom()

    def _show_detail(self) -> None:
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return
        r = rows[0].row()
        text = self._table.item(r, 3).data(QtCore.Qt.UserRole) or ""
        try:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except ValueError:
            pass
        self._detail.setPlainText(f"{self._table.item(r, 1).text()}\n\n{text}")

    def shutdown(self) -> None:
        self._link.disconnect()
