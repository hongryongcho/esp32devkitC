"""Main window: connection toolbar + Operation / Config / MQTT / Trend / Console / Log review tabs.

Board link ("session") — toolbar [접속] chooses how it starts:

Serial (origin "serial"): USB cable to one board.
  * When the board reports its MQTT is connected (hello.r "console", or a {"t":"console"} notice),
    the monitor connects to the same broker, sends hello on BAGO/<m><n>/Console/In and, once the
    board answers on Console/Out, closes the Serial port. All commands then go over MQTT.
  * If MQTT goes quiet (no line for MQTT_STALE_S) or drops, the monitor reopens the Serial port and
    sends hello there; a Serial command makes the board print to Serial again (src/Console.h).

MQTT (origin "mqtt"): no cable, a board on the broker chosen by device (M2, M3, ...).
  * Broker = MQTT tab '접속 설정'. Subscribe BAGO/<dev>/Console/Out, publish hello on
    BAGO/<dev>/Console/In until the board answers (a Console/In line switches the board's output
    to MQTT, Console::onInput). No Serial fallback: when the board goes quiet the monitor keeps
    sending hello until it answers again (board reboot, WiFi drop).
  * One board at a time. Choosing another device ends the current session first (streams of the
    old board are turned off, broker connection closed) and then connects to the new one.
  * [장비 찾기] lists boards seen on BAGO/+/Status and BAGO/+/Console/Out.
"""
from __future__ import annotations

import collections
import re
import queue
import time
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from core import recipe as rc
from core.link import SerialLink, list_serial_ports
from core import channels as ch
from core import fw_version
from core import log_store
from core.mqtt_link import MqttLink, MqttSettings, default_client_id
from core.protocol import in_to_values, make_request, out_to_values, parse_line
from core.recorder import Recorder
from core.autotest import AutoTest
from core.stats import StreamStats
from ui import theme
from ui.config_view import ConfigView
from ui.console_view import ConsoleView
from ui.hw_view import MODES as HW_MODES, HwPage
from ui.logreview_view import LogReviewView
from ui.mqtt_view import MqttView
from ui.network_view import NetworkPage
from ui.operation_view import OperationView
from ui.recipe_store import RecipeStore
from ui.algo_view import STAGES as ALGO_STAGES, AlgoPage
from ui.stream_settings import StreamSettings
from ui.trend_plot import TrendPlot

BAUDS = [115200, 230400, 460800, 921600]
STALE_SEC = 3.0              # stream older than this counts as stopped
HELLO_DELAY_MS = 300         # wait after opening the port before "hello"
HELLO_TIMEOUT_MS = 2000
MAX_EVENTS_PER_TICK = 500
BOARD_TS_BACKSTEP_MS = 2000  # board "ts" this much below the last one: the board restarted
REBOOT_REHELLO_MS = 6000     # board reboot -> send hello again (re-enables streams, re-reads config)
TX_PACE_MS = 120             # gap between queued lines (each recipe write is an NVS flash write)

MQTT_SWITCH_TIMEOUT_S = 12   # serial -> mqtt: wait this long for the first Console/Out line
MQTT_PING_S = 3              # mqtt mode: ping period
MQTT_STALE_S = 8             # mqtt mode: no line for this long -> back to serial
MQTT_RETRY_COOLDOWN_S = 30   # after a failed/ended mqtt session, wait before switching again
SERIAL_REOPEN_MS = 3000
MANUAL_HOLD_LEASE_S = 300    # board keeps manual outputs 5 min without a refresh, then F/W control (IDLE_WAIT)
MANUAL_HOLD_REFRESH_S = 180  # refresh every 3 min while 출력 수동 제어 is on
MQTT_HELLO_RETRY_S = 3       # direct mqtt session: resend hello while the board has not answered
DISCOVER_S = 6               # [장비 찾기]: listen this long

DEVICE_RE = re.compile(r"^(?:BAGO/)?([A-Za-z])\s*(\d{1,3})$")


def device_base(text: str) -> str:
    """'M2', 'm 2', 'BAGO/M2' -> 'BAGO/M2' ('' if not a device id). The letter keeps its case:
    the board builds the topic from its own mqtt_mode character (consoleBaseTopic)."""
    m = DEVICE_RE.match("".join(text.split()))
    return f"BAGO/{m.group(1)}{int(m.group(2))}" if m else ""


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, log_dir: Path, port: str = "", baud: int = 921600, via: str = "",
                 device: str = "", log_keep_days: int = log_store.KEEP_DAYS) -> None:
        super().__init__()
        self.setWindowTitle("BATAGOTA Monitor")
        self.resize(1450, 900)
        self._log_dir = Path(log_dir)
        self._log_keep_days = log_keep_days
        self._link = SerialLink()
        self._recorder: Recorder | None = None
        self._req_id = 0
        self._proto_ok = False
        self._board_ts: int | None = None        # last board millis() seen in a protocol message ("ts")
        self._last_state: int | None = None
        self._last_in: dict[str, Any] = {}       # latest in_to_values() / out_to_values()
        self._last_out: dict[str, Any] = {}
        self._stats = {"in": StreamStats(), "out": StreamStats(), "status": StreamStats()}
        self._store = RecipeStore()
        self._recipe_parser = rc.RecipeTextParser()
        self._tx_queue: collections.deque[str] = collections.deque()
        self._tx_timer = QtCore.QTimer(self)
        self._tx_timer.setInterval(TX_PACE_MS)
        self._tx_timer.timeout.connect(self._tx_next)

        # board session / link mode
        self._session = False                 # user pressed [연결] and has not disconnected
        self._mode = "serial"                 # "serial" | "mqtt" | "switching"
        self._serial_port = ""
        self._serial_baud = 0
        self._bmq = MqttLink()                # board console over MQTT
        self._bmq_state = "disconnected"
        self._bmq_base = ""
        self._bmq_last_rx = 0.0
        self._bmq_last_ping = 0.0
        self._switch_deadline = 0.0
        self._mqtt_cooldown_until = 0.0
        self._board_mqtt_up = False
        self._board_base = ""
        self._reopen_timer = QtCore.QTimer(self)
        self._reopen_timer.setInterval(SERIAL_REOPEN_MS)
        self._reopen_timer.timeout.connect(self._try_reopen_serial)
        self._origin = "serial"               # how the session started: "serial" | "mqtt" (no cable)
        self._wait_warned = False             # direct mqtt: "board does not answer" logged once
        self._qs = QtCore.QSettings("BOPDrv", "Monitor")
        self._disc = MqttLink()               # [장비 찾기]: short-lived broker listener
        self._disc_until = 0.0
        self._disc_found: dict[str, str] = {}

        # ---------------- toolbar ----------------
        tb = self.addToolBar("연결")
        tb.setMovable(False)
        brand = QtWidgets.QLabel(f"  BATAGOTA <span style='color:{theme.ACCENT}'>Monitor</span>  ")
        brand.setStyleSheet(f"color:{theme.TEXT}; font-size:13pt; font-weight:800;")
        tb.addWidget(brand)
        self._dot = QtWidgets.QLabel("●")
        tb.addWidget(self._dot)
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" 접속 "))
        self._via = QtWidgets.QComboBox()
        self._via.addItem("Serial (USB)", "serial")
        self._via.addItem("MQTT (원격)", "mqtt")
        self._via.setToolTip("Serial: USB 케이블로 연결된 장비 1대\n"
                             "MQTT: 케이블 없이 브로커를 통해 장비 번호(M2, M3 …)로 접속")
        tb.addWidget(self._via)
        # serial widgets
        self._serial_actions: list[QtGui.QAction] = []
        self._serial_actions.append(tb.addWidget(QtWidgets.QLabel("  포트 ")))
        self._port = QtWidgets.QComboBox()
        self._port.setEditable(True)
        self._port.setMinimumWidth(260)
        self._serial_actions.append(tb.addWidget(self._port))
        b_refresh = QtWidgets.QPushButton("새로고침")
        b_refresh.clicked.connect(self._refresh_ports)
        self._serial_actions.append(tb.addWidget(b_refresh))
        self._serial_actions.append(tb.addWidget(QtWidgets.QLabel("  속도 ")))
        self._baud = QtWidgets.QComboBox()
        self._baud.setEditable(True)
        for b in BAUDS:
            self._baud.addItem(str(b))
        self._baud.setCurrentText(str(baud))
        self._serial_actions.append(tb.addWidget(self._baud))
        # mqtt widgets
        self._mqtt_actions: list[QtGui.QAction] = []
        self._mqtt_actions.append(tb.addWidget(QtWidgets.QLabel("  장비 ")))
        self._device = QtWidgets.QComboBox()
        self._device.setEditable(True)
        self._device.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self._device.setMinimumWidth(170)
        self._device.lineEdit().setPlaceholderText("예: M2")
        self._device.setToolTip("장비 번호 (보드 Config → WiFi / MQTT 의 모드 문자 + 번호, 토픽 BAGO/M2/...)\n"
                                "접속 중에 다른 장비를 고르면 기존 접속을 끊고 새 장비에 접속합니다.")
        self._device.activated.connect(lambda *_: self._on_device_chosen())
        self._device.lineEdit().returnPressed.connect(self._on_device_chosen)
        self._mqtt_actions.append(tb.addWidget(self._device))
        self._b_discover = QtWidgets.QPushButton("장비 찾기")
        self._b_discover.setToolTip(f"브로커에서 {DISCOVER_S}초 동안 BAGO/+/Status 를 듣고 응답한 장비를 목록에 추가합니다")
        self._b_discover.clicked.connect(self._discover)
        self._mqtt_actions.append(tb.addWidget(self._b_discover))
        self._broker_lbl = QtWidgets.QLabel()
        self._broker_lbl.setStyleSheet(f"color:{theme.MUTED};")
        self._broker_lbl.setToolTip("브로커 설정은 MQTT 탭 '접속 설정'에서 바꿉니다")
        self._mqtt_actions.append(tb.addWidget(self._broker_lbl))
        self._b_connect = QtWidgets.QPushButton("연결")
        self._b_connect.setObjectName("primary")
        self._b_connect.setMinimumWidth(96)
        self._b_connect.clicked.connect(self._toggle_connect)
        tb.addWidget(self._b_connect)
        tb.addSeparator()
        self._mode_lbl = QtWidgets.QLabel()
        self._mode_lbl.setMinimumWidth(150)
        self._mode_lbl.setAlignment(QtCore.Qt.AlignCenter)
        tb.addWidget(self._mode_lbl)
        self._auto_mqtt = QtWidgets.QCheckBox("MQTT 자동 전환")
        self._auto_mqtt.setToolTip("보드가 MQTT 브로커에 연결되면 Serial 대신 MQTT(Console 토픽)로 통신합니다.\n"
                                   "MQTT가 끊기면 자동으로 Serial로 돌아옵니다.")
        self._auto_mqtt.setChecked(True)
        self._serial_actions.append(tb.addWidget(self._auto_mqtt))
        self._hw_lbl = QtWidgets.QLabel()
        self._hw_lbl.setAlignment(QtCore.Qt.AlignCenter)
        self._hw_lbl.setToolTip("I/O 보드 상태 (Config → I/O 보드)")
        tb.addWidget(self._hw_lbl)
        self._fw_lbl = QtWidgets.QLabel()             # board firmware version (hello.r "fw")
        self._fw_lbl.setAlignment(QtCore.Qt.AlignCenter)
        self._fw_lbl.setVisible(False)
        self._fw_warned: tuple[str, str] | None = None
        tb.addWidget(self._fw_lbl)
        tb.addSeparator()
        self._record = QtWidgets.QCheckBox("기록 (SQLite)")
        self._record.setChecked(True)
        self._record.toggled.connect(self._on_record_toggled)
        tb.addWidget(self._record)
        b_logdir = QtWidgets.QPushButton("기록 폴더")
        b_logdir.clicked.connect(self._open_log_dir)
        tb.addWidget(b_logdir)

        # ---------------- tabs ----------------
        self._op = OperationView(self._store)
        self._stream = StreamSettings()
        self._net = NetworkPage()
        self._hw = HwPage()
        self._algo = {stage: AlgoPage(stage, heading, note) for stage, _, heading, note in ALGO_STAGES}
        self._config = ConfigView(self._store, self._net, self._stream, self._hw,
                                  [(nav, self._algo[stage]) for stage, nav, _, _ in ALGO_STAGES])
        self._mqtt = MqttView(self._net.values)
        self._trend = TrendPlot(live=True)
        self._console = ConsoleView()
        self._review = LogReviewView(self._log_dir)
        tabs = QtWidgets.QTabWidget()
        tabs.setDocumentMode(True)
        tabs.addTab(self._op, "운전")
        tabs.addTab(self._config, "Config")
        tabs.addTab(self._mqtt, "MQTT")
        tabs.addTab(self._trend, "트렌드")
        tabs.addTab(self._console, "콘솔")
        tabs.addTab(self._review, "로그 검토")
        for w in (self._trend, self._console, self._review):
            w.layout().setContentsMargins(14, 14, 14, 14)
        self.setCentralWidget(tabs)
        self._op.command.connect(self.send_command)
        self._op.process.request.connect(self.send_request)
        self._stream.request.connect(self.send_request)
        self._net.request.connect(self.send_request)
        self._hw.request.connect(self.send_request)
        for page in self._algo.values():
            page.request.connect(self.send_request)
        self._hw.mode_changed.connect(self._on_hw_mode)
        self._config.recipe.commands.connect(self.send_paced)
        self._console.command.connect(self._on_console_command)
        self._autotest = AutoTest(self.send_command, self.send_request, self)
        self._autotest.log.connect(self._console.append_info)
        self._op.manual_changed.connect(self._on_manual_changed)
        self._hold_timer = QtCore.QTimer(self)        # refresh the board's manual output hold lease
        self._hold_timer.setInterval(MANUAL_HOLD_REFRESH_S * 1000)
        self._hold_timer.timeout.connect(self._send_manual_hold)
        self._hold_resent = 0.0

        # ---------------- status bar ----------------
        self._sb_link = QtWidgets.QLabel("연결 안 됨")
        self._sb_rx = QtWidgets.QLabel("")
        self._sb_rec = QtWidgets.QLabel("")
        sb = self.statusBar()
        sb.addWidget(self._sb_link)
        sb.addWidget(self._sb_rx, 1)
        sb.addPermanentWidget(self._sb_rec)

        # ---------------- timers ----------------
        self._drain_timer = QtCore.QTimer(self)
        self._drain_timer.timeout.connect(self._drain)
        self._drain_timer.start(30)
        self._slow_timer = QtCore.QTimer(self)
        self._slow_timer.timeout.connect(self._tick_1s)
        self._slow_timer.start(1000)
        self._log_timer = QtCore.QTimer(self)          # log retention: also while running for days
        self._log_timer.timeout.connect(self._housekeep_logs)
        self._log_timer.start(3600 * 1000)

        self._refresh_ports()
        if port:
            self._port.setCurrentText(port)
        for d in self._qs.value("session/devices") or []:
            if device_base(str(d)) and self._device.findText(str(d)) < 0:
                self._device.addItem(str(d))
        if device:
            self._device.setCurrentText(device)
        else:
            self._device.setCurrentText(str(self._qs.value("session/device") or ""))
        via = via or ("mqtt" if device else str(self._qs.value("session/via") or "serial"))
        self._via.setCurrentIndex(max(self._via.findData(via), 0))
        self._via.currentIndexChanged.connect(self._on_via_changed)
        self._on_via_changed()
        self._set_connected_ui(False)
        self._update_mode_ui()
        self._on_hw_mode("")
        QtCore.QTimer.singleShot(1500, self._housekeep_logs)   # after the window is up

    # ------------------------------------------------------------------ serial / mqtt toolbar
    def _on_via_changed(self, *_: Any) -> None:
        mqtt = self._via.currentData() == "mqtt"
        for a in self._serial_actions:
            a.setVisible(not mqtt)
        for a in self._mqtt_actions:
            a.setVisible(mqtt)
        self._broker_lbl.setText(f"  브로커 {self._mqtt.broker_url()}  ")
        self._qs.setValue("session/via", self._via.currentData())

    def _remember_device(self, text: str) -> None:
        if self._device.findText(text) < 0:
            self._device.addItem(text)
        self._qs.setValue("session/device", text)
        self._qs.setValue("session/devices", [self._device.itemText(i) for i in range(self._device.count())])

    def _on_device_chosen(self) -> None:
        """Device picked/typed in the toolbar. While a direct MQTT session runs, a different device
        ends that session first and then connects to the new one."""
        text = self._device.currentText().strip()
        base = device_base(text)
        if not base or not (self._session and self._origin == "mqtt"):
            return
        if base == self._bmq_base:
            return
        self._console.append_info(f"장비 전환: {self._bmq_base} → {base}")
        self.disconnect_port(f"장비 전환 → {base[5:]}")
        self.connect_mqtt()

    def _discover(self) -> None:
        if self._disc_until:
            return
        s = self._mqtt.broker_settings()
        if not s.host:
            QtWidgets.QMessageBox.warning(self, "장비 찾기", "MQTT 탭 '접속 설정'에 브로커 주소를 입력하세요.")
            return
        self._disc_found.clear()
        self._disc.unsubscribe_all()
        self._disc.subscribe("BAGO/+/Status")
        self._disc.subscribe("BAGO/+/Console/Out")
        self._disc.connect(s)
        self._disc_until = time.time() + DISCOVER_S
        self._b_discover.setEnabled(False)
        self._b_discover.setText(f"찾는 중… {DISCOVER_S}")
        self._console.append_info(f"장비 찾기: {s.url()}  BAGO/+/Status, BAGO/+/Console/Out  ({DISCOVER_S}초)")

    def _drain_discover(self, now: float) -> None:
        q = self._disc.events
        while True:
            try:
                ev = q.get_nowait()
            except queue.Empty:
                break
            if ev.kind == "message":
                parts = ev.topic.split("/")
                if len(parts) >= 3 and device_base(parts[1]):
                    self._disc_found.setdefault(parts[1], parts[2])
            elif ev.kind == "state" and ev.text == "refused":
                self._console.append_info("장비 찾기: 브로커가 거부 (MQTT 탭의 사용자 ID / 비밀번호 확인)")
                self._disc_until = now
        if not self._disc_until:
            return
        left = self._disc_until - now
        if left > 0:
            self._b_discover.setText(f"찾는 중… {int(left) + 1}")
            return
        self._disc.disconnect()
        self._disc.unsubscribe_all()
        self._disc_until = 0.0
        self._b_discover.setEnabled(True)
        self._b_discover.setText("장비 찾기")
        found = sorted(self._disc_found, key=lambda d: (d[0], int(d[1:])))
        for d in found:
            if self._device.findText(d) < 0:
                self._device.addItem(d)
        self._qs.setValue("session/devices", [self._device.itemText(i) for i in range(self._device.count())])
        if found:
            self._console.append_info("장비 찾기: " + ", ".join(found))
            if not device_base(self._device.currentText()):
                self._device.setCurrentText(found[0])
        else:
            self._console.append_info("장비 찾기: 응답한 장비 없음 (장비 전원·WiFi·브로커 설정 확인)")
        if found and not self._session:
            self._device.showPopup()

    def _on_hw_mode(self, mode: str) -> None:
        self._op.process.set_hw_mode(mode)
        if not mode:
            self._hw_lbl.setText("")
            self._hw_lbl.setStyleSheet("")
            return
        text, color, _ = HW_MODES.get(mode, (mode, theme.IDLE, ""))
        self._hw_lbl.setText(text)
        self._hw_lbl.setMinimumWidth(self._hw_lbl.fontMetrics().horizontalAdvance(text) + 36)
        self._hw_lbl.setStyleSheet(f"background:{color}; color:white; border-radius:10px; padding:3px 10px;"
                                   f" font-weight:700;")

    def _set_connected_ui(self, on: bool) -> None:
        self._dot.setStyleSheet(f"color:{theme.OK if on else theme.IDLE}; font-size:14pt;")
        self._dot.setToolTip("연결됨" if on else "연결 안 됨")
        self._b_connect.setObjectName("" if on else "primary")
        theme.repolish(self._b_connect)
        self._op.set_connected(on)
        self._config.recipe.set_connected(on)
        self._net.set_connected(on)
        self._hw.set_connected(on)
        for page in self._algo.values():
            page.set_connected(on)

    def _update_mode_ui(self) -> None:
        if not self._session:
            text, color = ("MQTT" if self._via.currentData() == "mqtt" else "Serial"), theme.IDLE
        elif self._mode == "mqtt":
            text, color = f"MQTT · {self._bmq_base}", theme.OK
        elif self._mode == "switching" and self._origin == "mqtt":
            if not self._bmq.connected:
                text, color = f"브로커 접속 중… · {self._bmq_base}", theme.WARN
            elif self._wait_warned:
                text, color = f"장비 응답 없음 · {self._bmq_base}", theme.ERR
            else:
                text, color = f"장비 응답 대기… · {self._bmq_base}", theme.WARN
        elif self._mode == "switching":
            text, color = "MQTT 전환 중…", theme.WARN
        elif not self._link.is_open:
            text, color = "Serial 재연결 중…", theme.ERR
        else:
            text, color = f"Serial · {self._serial_port}", theme.ACCENT
        self._mode_lbl.setText(text)
        self._mode_lbl.setMinimumWidth(max(150, self._mode_lbl.fontMetrics().horizontalAdvance(text) + 36))
        self._mode_lbl.setStyleSheet(f"background:{color}; color:white; border-radius:10px; padding:3px 10px;"
                                     f" font-weight:700;")
        if self._session:
            self._sb_link.setText(text if self._mode == "mqtt" or self._origin == "mqtt"
                                  else f"{self._serial_port} @ {self._serial_baud}")

    def _link_ready(self) -> bool:
        """A command can be sent to the board now."""
        if not self._session:
            return False
        if self._mode == "mqtt":
            return self._bmq.connected
        if self._mode == "switching":
            return False      # a Serial command now would pull the board's output back to Serial
        return self._link.is_open

    # ------------------------------------------------------------------ ports
    def _refresh_ports(self) -> None:
        current = self._port.currentData() or self._port.currentText()
        self._port.clear()
        for dev, desc in list_serial_ports():
            self._port.addItem(f"{dev}  ({desc})", dev)
        idx = self._port.findData(current)
        if idx >= 0:
            self._port.setCurrentIndex(idx)

    def _selected_port(self) -> str:
        data = self._port.currentData()
        if data and self._port.currentText().startswith(data):
            return data
        return self._port.currentText().split()[0] if self._port.currentText().strip() else ""

    # ------------------------------------------------------------------ connect
    def connect_port(self) -> None:
        port = self._selected_port()
        try:
            baud = int(self._baud.currentText())
        except ValueError:
            QtWidgets.QMessageBox.warning(self, "연결", "속도 값이 올바르지 않습니다.")
            return
        if not port:
            QtWidgets.QMessageBox.warning(self, "연결", "포트를 선택하세요.")
            return
        try:
            self._link.open(port, baud)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "연결 실패", f"{port} 열기 실패:\n{exc}")
            return
        self._session = True
        self._origin = "serial"
        self._mode = "serial"
        self._serial_port, self._serial_baud = port, baud
        self._mqtt_cooldown_until = 0.0
        self._console.append_info(f"connected {port} @ {baud}")
        self._begin_session_ui()
        QtCore.QTimer.singleShot(HELLO_DELAY_MS, lambda: self.send_request("hello", {}))
        QtCore.QTimer.singleShot(HELLO_DELAY_MS + HELLO_TIMEOUT_MS, self._check_hello)

    def connect_mqtt(self) -> None:
        """Direct MQTT session: no Serial port, the board is found by its device id (M2, M3, ...)."""
        if not self._bmq.available:
            QtWidgets.QMessageBox.warning(self, "연결", "paho-mqtt 가 설치되어 있지 않습니다 (run_monitor.bat 다시 실행).")
            return
        text = self._device.currentText().strip()
        base = device_base(text)
        if not base:
            QtWidgets.QMessageBox.warning(self, "연결", "장비 번호를 입력하세요 (예: M2).\n"
                                          "모르면 [장비 찾기]로 브로커에 있는 장비를 찾을 수 있습니다.")
            return
        s = self._mqtt.broker_settings()
        if not s.host:
            QtWidgets.QMessageBox.warning(self, "연결", "MQTT 탭 '접속 설정'에 브로커 주소를 입력하세요.")
            return
        self._remember_device(text)
        self._broker_lbl.setText(f"  브로커 {s.url()}  ")
        self._session = True
        self._origin = "mqtt"
        self._serial_port, self._serial_baud = base, 0      # recorder file name / metadata
        self._bmq_base = self._board_base = base
        self._board_mqtt_up = True
        self._console.append_info(f"MQTT 장비 접속: {s.url()}  {base}/Console/In|Out")
        self._begin_session_ui()
        self._wait_for_board("접속")
        self._bmq.unsubscribe_all()
        self._bmq.subscribe(f"{base}/Console/Out")
        self._bmq.connect(s)
        self._update_mode_ui()

    def _begin_session_ui(self) -> None:
        self._b_connect.setText("연결 해제")
        self._via.setEnabled(False)
        self._port.setEnabled(False)
        self._baud.setEnabled(False)
        self._trend.clear()
        for s in self._stats.values():
            s.reset()
        self._proto_ok = False
        self._board_ts = None
        self._set_connected_ui(True)
        self._update_mode_ui()
        self._stream.set_proto_info("프로토콜: 확인 중…")
        if self._record.isChecked():
            self._start_recorder()

    def _wait_for_board(self, why: str) -> None:
        """Direct MQTT session: (re)enter 'waiting for the board'. hello is sent on Console/In every
        MQTT_HELLO_RETRY_S until a Console/Out line arrives (_tick_link)."""
        self._mode = "switching"
        self._wait_warned = False
        self._switch_deadline = time.time() + MQTT_SWITCH_TIMEOUT_S
        self._bmq_last_ping = 0.0
        if why != "접속":
            self._console.append_info(f"장비 응답 대기 ({why}): {self._bmq_base}")
        self._update_mode_ui()

    def _send_bmq_hello(self) -> None:
        self._req_id += 1
        self._bmq_last_ping = time.time()
        self._bmq.publish(f"{self._bmq_base}/Console/In", make_request("hello", None, self._req_id))

    def _show_fw(self, fw: object, build: str = "") -> None:
        """Toolbar firmware version; asks for a firmware (or monitor) update once per board."""
        level, msg = fw_version.check(fw)
        v = fw_version.parse(fw)
        text = f"FW {fw_version.fmt(v)}" if v else "FW ?"
        color = {"ok": theme.OK, "old": theme.ERR, "unknown": theme.ERR, "new": theme.WARN}[level]
        if level != "ok":
            text += "  업데이트 필요" if level != "new" else "  모니터 업데이트 필요"
        self._fw_lbl.setText(text)
        self._fw_lbl.setToolTip(msg + (f"\n빌드 {build}" if build else "")
                                + f"\n이 모니터가 지원하는 최소 펌웨어: {fw_version.fmt(fw_version.MIN_FW)}")
        self._fw_lbl.setStyleSheet(f"background:{color}; color:white; border-radius:10px; padding:3px 10px;"
                                   f" font-weight:700;")
        self._fw_lbl.setVisible(True)
        self._console.append_info(msg.replace("\n", " "))
        key = (self._serial_port, str(fw))
        if level != "ok" and key != self._fw_warned:
            self._fw_warned = key
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, "펌웨어 버전",
                                        msg + f"\n\n이 모니터가 지원하는 최소 펌웨어: {fw_version.fmt(fw_version.MIN_FW)}",
                                        QtWidgets.QMessageBox.Ok, self)
            box.setModal(False)            # data keeps flowing while the notice is open
            box.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            box.show()

    def _check_hello(self) -> None:
        if self._link_ready() and not self._proto_ok and self._mode == "serial":
            self._stream.set_proto_info("프로토콜: 응답 없음 (이전 펌웨어 → 상세 상태 JSON만 표시)")
            self._console.append_info("no hello.r: firmware without JSON protocol, legacy status only")
            self._show_fw(None)
            self._config.recipe.read_all()
            self._net.handle_response("cfg.net.get.r", {"ok": False, "err": "UNKNOWN_TYPE"})

    def disconnect_port(self, reason: str = "") -> None:
        if self._op.manual_on and self._link_ready():
            # Leaving the board under manual output control: release it now, the board switches
            # relays/FETs OFF (instead of only after the 5 min lease).
            self._req_id += 1
            line = make_request("manual", {"hold": False}, self._req_id)
            try:
                if self._mode == "mqtt":
                    self._bmq.publish(f"{self._bmq_base}/Console/In", line, wait=1.0)
                else:
                    self._link.send_line(line)
                self._console.append_info("수동 출력 제어 해제 (보드 릴레이·FET OFF)")
            except Exception as exc:
                self._console.append_info(f"수동 출력 제어 해제 실패 ({exc}): 보드가 5분 뒤 스스로 해제합니다")
        if self._mode == "mqtt" and self._bmq.connected and self._origin == "mqtt":
            # Leaving this board: stop its in/out streams so it does not keep publishing them to the
            # broker for nobody (runtime only, the next hello turns them on again).
            self._req_id += 1
            self._bmq.publish(f"{self._bmq_base}/Console/In",
                              make_request("stream", {"in": False, "out": False}, self._req_id), wait=1.0)
        self._session = False
        self._tx_queue.clear()
        self._tx_timer.stop()
        self._reopen_timer.stop()
        self._bmq.disconnect()
        self._bmq.unsubscribe_all()           # next session must not get the old board's Console/Out
        self._bmq_state = "disconnected"
        self._board_mqtt_up = False
        self._board_base = ""
        self._mode = "serial"
        self._link.close()
        self._stop_recorder()
        self._b_connect.setText("연결")
        self._via.setEnabled(True)
        self._port.setEnabled(True)
        self._baud.setEnabled(True)
        self._sb_link.setText("연결 안 됨" + (f" ({reason})" if reason else ""))
        self._console.append_info("disconnected" + (f": {reason}" if reason else ""))
        self._stream.set_proto_info("프로토콜: 연결 안 됨")
        self._fw_lbl.setVisible(False)
        self._fw_warned = None
        self._set_connected_ui(False)
        self._update_mode_ui()

    def _toggle_connect(self) -> None:
        if self._session:
            self.disconnect_port()
        elif self._via.currentData() == "mqtt":
            self.connect_mqtt()
        else:
            self.connect_port()

    # ------------------------------------------------------------------ serial <-> mqtt
    def _board_mqtt_settings(self) -> MqttSettings | None:
        v = self._net.board_values()
        if not v.get("mqtt_server"):
            return None
        return MqttSettings(host=v["mqtt_server"], port=int(v.get("mqtt_port") or 1883),
                            transport=v.get("mqtt_transport", "tcp"), path=v.get("mqtt_path", ""),
                            version=v.get("mqtt_version", "3.1.1"), username=v.get("mqtt_user", ""),
                            password=v.get("mqtt_pass", ""), client_id=default_client_id())

    def _maybe_switch_to_mqtt(self, why: str) -> None:
        if not (self._session and self._mode == "serial" and self._auto_mqtt.isChecked() and self._board_mqtt_up):
            return
        if time.time() < self._mqtt_cooldown_until:
            return
        s = self._board_mqtt_settings()
        if s is None:
            if self._link.is_open:
                self._net.read()          # need the broker settings first (reply triggers us again)
            return
        v = self._net.board_values()
        self._bmq_base = self._board_base or f"BAGO/{v.get('mqtt_mode', 'M')}{v.get('mqtt_dev_no', 0)}"
        self._mode = "switching"
        self._switch_deadline = time.time() + MQTT_SWITCH_TIMEOUT_S
        self._console.append_info(f"MQTT 전환 시도 ({why}): {s.url()}  topic {self._bmq_base}/Console/*")
        self._bmq.subscribe(f"{self._bmq_base}/Console/Out")
        self._bmq.connect(s)
        self._update_mode_ui()

    def _switch_done(self) -> None:
        hello_pending = time.time() - self._bmq_last_ping < MQTT_HELLO_RETRY_S
        self._mode = "mqtt"
        self._bmq_last_rx = time.time()
        self._bmq_last_ping = time.time()
        if self._origin == "mqtt":
            self._console.append_info(f"장비 응답: {self._bmq_base}  (MQTT 모드)")
            if not self._proto_ok and not hello_pending:
                # board came back by itself (reboot / WiFi): hello turns its streams on again
                QtCore.QTimer.singleShot(200, self._send_bmq_hello)
        else:
            self._link.close()            # Serial is not used while MQTT carries the board link
            self._console.append_info(f"MQTT 모드: {self._bmq_base}/Console/In|Out  (Serial {self._serial_port} 닫음)")
        self._update_mode_ui()
        self._resume_tx()

    def _abort_switch(self, why: str) -> None:
        self._console.append_info(f"MQTT 전환 실패: {why} → Serial 유지")
        self._bmq.disconnect()
        self._bmq.unsubscribe_all()
        self._mode = "serial"
        self._mqtt_cooldown_until = time.time() + MQTT_RETRY_COOLDOWN_S
        self._update_mode_ui()
        self._resume_tx()

    def _fallback_to_serial(self, why: str) -> None:
        if self._origin == "mqtt":        # no cable: keep the broker connection and wait for the board
            self._wait_for_board(why)
            return
        self._console.append_info(f"MQTT 끊김: {why} → Serial로 전환")
        self._bmq.disconnect()
        self._bmq.unsubscribe_all()
        self._mode = "serial"
        self._board_mqtt_up = False
        self._mqtt_cooldown_until = time.time() + MQTT_RETRY_COOLDOWN_S
        self._try_reopen_serial()

    def _try_reopen_serial(self) -> None:
        if not self._session or self._mode != "serial":
            self._reopen_timer.stop()
            return
        if not self._link.is_open:
            try:
                self._link.open(self._serial_port, self._serial_baud)
            except Exception as exc:
                self._console.append_info(f"Serial {self._serial_port} 열기 실패 ({exc}), {SERIAL_REOPEN_MS // 1000}초 후 재시도")
                self._reopen_timer.start()
                self._update_mode_ui()
                return
        self._reopen_timer.stop()
        self._console.append_info(f"Serial {self._serial_port} 다시 연결")
        self._update_mode_ui()
        # A Serial command makes the board print to Serial again (Console::onInput).
        QtCore.QTimer.singleShot(HELLO_DELAY_MS, lambda: self.send_request("hello", {}))
        QtCore.QTimer.singleShot(HELLO_DELAY_MS + 200, self._resume_tx)

    def _resume_tx(self) -> None:
        if self._tx_queue and self._link_ready() and not self._tx_timer.isActive():
            self._tx_timer.start()

    def _on_console_notice(self, d: dict[str, Any], via: str) -> None:
        """{"t":"console"} from the board: where its output goes now."""
        mode, reason = d.get("mode"), d.get("reason", "")
        if d.get("base"):
            self._board_base = str(d["base"])
        self._console.append_info(f"보드 출력 경로 → {mode} ({reason}, {via})")
        if mode == "mqtt" and via == "serial":
            self._board_mqtt_up = True
            # The board stopped printing to Serial: follow it over MQTT (or call it back to Serial).
            if self._auto_mqtt.isChecked() and time.time() >= self._mqtt_cooldown_until:
                self._maybe_switch_to_mqtt(reason)
            else:
                self.send_request("ping", {})
        elif mode == "serial" and reason == "mqtt_disconnected":
            self._board_mqtt_up = False

    # ------------------------------------------------------------------ recorder
    def _start_recorder(self) -> None:
        if self._recorder is not None or not self._session:
            return
        self._housekeep_logs()
        path = Recorder.default_path(self._log_dir, self._serial_port)
        self._recorder = Recorder(path, self._serial_port, self._serial_baud)
        self._sb_rec.setText(f"기록 중: {path.parent.parent.name}/{path.parent.name}/{path.name}")

    def _housekeep_logs(self) -> None:
        """Old flat log files -> YYYY-MM/DD folders; delete day folders older than the retention."""
        try:
            moved = log_store.organize(self._log_dir)
            removed = [] if self._log_keep_days <= 0 else log_store.prune(
                self._log_dir, self._log_keep_days, self._recorder.path if self._recorder else None)
        except OSError as exc:
            self._console.append_info(f"로그 정리 실패: {exc}")
            return
        if moved:
            self._console.append_info(f"로그 {moved}개를 월/일 폴더로 정리했습니다 ({self._log_dir})")
        if removed:
            self._console.append_info(f"{self._log_keep_days}일이 지난 로그 {len(removed)}개를 삭제했습니다")

    def _stop_recorder(self) -> None:
        if self._recorder is not None:
            self._recorder.close()
            self._recorder = None
        self._sb_rec.setText("")

    def _on_record_toggled(self, on: bool) -> None:
        if on:
            self._start_recorder()
        else:
            self._stop_recorder()

    def _open_log_dir(self) -> None:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(self._log_dir.resolve())))

    # ------------------------------------------------------------------ tx
    @QtCore.Slot(str)
    def _on_console_command(self, text: str) -> None:
        """Console input: '/test ...' runs the automatic tests (core/autotest.py), the rest goes to the board."""
        if text.startswith("/test"):
            self._autotest.command(text.split()[1:])
            return
        self.send_command(text)

    def send_command(self, text: str) -> None:
        if self._session and self._mode == "switching":
            self._tx_queue.append(text)       # sent over the new link once the switch resolves
            return
        if not self._link_ready():
            self._console.append_info(f"not connected, not sent: {text}")
            return
        try:
            if self._mode == "mqtt":
                if not self._bmq.publish(f"{self._bmq_base}/Console/In", text):
                    raise RuntimeError("MQTT publish failed")
            else:
                self._link.send_line(text)
        except Exception as exc:
            self._console.append_info(f"send failed: {exc}")
            return
        ts = time.time()
        self._console.append_tx(ts, text if self._mode != "mqtt" else f"[MQTT] {text}")
        if self._recorder:
            self._recorder.add_text(ts, "tx", text)

    @QtCore.Slot(list)
    def send_paced(self, lines: list) -> None:
        """Queue lines and send them TX_PACE_MS apart (the board's RX buffer is small)."""
        if self._session and self._mode == "switching":
            self._tx_queue.extend(lines)      # held until the serial -> mqtt switch resolves
            return
        if not self._link_ready():
            self._console.append_info("not connected, not sent: " + " / ".join(lines))
            return
        self._tx_queue.extend(lines)
        if not self._tx_timer.isActive():
            self._tx_next()
            self._tx_timer.start()

    def _tx_next(self) -> None:
        if not self._tx_queue or not self._link_ready():
            self._tx_timer.stop()
            return
        self.send_command(self._tx_queue.popleft())

    @QtCore.Slot(str, dict)
    def send_request(self, t: str, d: dict) -> None:
        self._req_id += 1
        self.send_command(make_request(t, d or None, self._req_id))

    # ------------------------------------------------------------------ rx
    def _in_stream_active(self, now: float) -> bool:
        age = self._stats["in"].age(now)
        return age is not None and age < STALE_SEC

    # ------------------------------------------------------------------ manual output hold
    def _on_manual_changed(self, on: bool) -> None:
        """출력 수동 제어: the board stops writing outputs in IDLE_WAIT while the lease is refreshed."""
        if on:
            self._hold_timer.start()
            self._send_manual_hold()
        else:
            self._hold_timer.stop()
            if self._link_ready():
                self.send_request("manual", {"hold": False})

    def _renew_lost_hold(self, v: dict[str, Any], ts: float) -> None:
        """출력 수동 제어 is on, the board is in IDLE_WAIT but reports no hold (out.mh=0): the hold
        was dropped on the board (reboot -> hold sent during START and ended on 'left IDLE_WAIT',
        state change, lease). Without it the algorithm overwrites every ba+set within a second."""
        if not (self._op.manual_on and v.get("manual_hold") == 0 and v.get("state") == 1000):
            return
        if ts - self._hold_resent < 3.0:
            return
        self._hold_resent = ts
        self._console.append_info("보드 수동 출력 유지가 풀려 있음 (IDLE_WAIT, mh=0): 다시 요청")
        self._send_manual_hold()

    def _send_manual_hold(self) -> None:
        if self._op.manual_on and self._link_ready():
            self.send_request("manual", {"hold": True, "lease_s": MANUAL_HOLD_LEASE_S})

    def _fill_status(self, d: dict[str, Any], ts: float) -> None:
        """Current firmware leaves out of the status JSON what the in/out streams carry
        (src/batagota.cpp printDebugJSON). Fill those keys from the latest in/out values so the
        status consumers (운전 탭, 공정, 기록) see the same dict as with older firmware."""
        out_age = self._stats["out"].age(ts)
        o = self._last_out if out_age is not None and out_age < STALE_SEC else {}
        i = self._last_in if self._in_stream_active(ts) else {}
        fill = {"state": o.get("state"), "ig_nm": o.get("ig"), "err_code": o.get("err"),
                "relay": o.get("relay"), "fet": o.get("fet"), "led": o.get("led"), "gpo": o.get("gpo"),
                "ext_dac": o.get("ext_dac"), "int_dac": o.get("int_dac"),
                "tc": i.get("tc"), "temp": i.get("temp"), "adc": i.get("adc"), "gpi": i.get("gpi")}
        for key, val in fill.items():
            if key not in d and val is not None:
                d[key] = val

    def _check_board_reboot(self, board_ts: Any) -> None:
        """Board millis() going backwards = the board restarted (power, brown-out when the I/O board is
        plugged in, watchdog, ...). It boots with the in/out streams off and only the legacy status on,
        and the status keeps the link looking alive, so say hello again: that turns the streams back on
        and renews the manual hold."""
        if not isinstance(board_ts, int) or isinstance(board_ts, bool):
            return
        prev, self._board_ts = self._board_ts, board_ts
        if prev is None or board_ts + BOARD_TS_BACKSTEP_MS >= prev:
            return
        self._console.append_info(f"보드 재부팅 감지 (ts {prev} → {board_ts} ms): hello 재전송 → in/out 스트림 다시 켬")
        self._proto_ok = False
        QtCore.QTimer.singleShot(HELLO_DELAY_MS, self._rehello)

    def handle_line(self, ts: float, line: str, via: str = "serial") -> None:
        p = parse_line(line)
        rec = self._recorder
        if p.kind in ("in", "out", "rsp", "msg"):
            self._check_board_reboot(p.data.get("ts"))
            self._autotest.on_board_ts(p.data.get("ts"))
        if p.kind == "in":
            self._stats["in"].update(ts, p.data.get("s"))
            v = in_to_values(p.body)
            self._last_in = v
            self._op.update_in(v)
            self._autotest.on_in(v)
            self._trend.add_sample(ts, {"tc": v["tc"], "temp": v["temp"], "state": self._last_state})
            if rec:
                rec.add_in(ts, line, p.data)
        elif p.kind == "out":
            self._stats["out"].update(ts, p.data.get("s"))
            v = out_to_values(p.body)
            self._last_out = v
            if isinstance(v["state"], int):
                self._last_state = v["state"]
            self._op.update_out(v, ts)
            self._autotest.on_out(v)
            self._renew_lost_hold(v, ts)
            for page in self._algo.values():
                page.set_live(v.get("algo_enabled"), v.get("algo_active"))
            if rec:
                rec.add_out(ts, line, p.data)
        elif p.kind == "status":
            self._stats["status"].update(ts)
            self._fill_status(p.data, ts)
            if isinstance(p.data.get("state"), int):
                self._last_state = p.data["state"]
            self._op.update_status(p.data, ts)
            if not self._in_stream_active(ts):      # trend from legacy only when no "in" stream
                self._trend.add_sample(ts, p.data)
            if rec:
                rec.add_status(ts, line, p.data)
        else:
            if p.kind == "rsp":
                self._autotest.on_rsp(p.t, p.body)
                self._handle_response(p.t, p.body)
            elif p.kind == "msg" and p.t == "console":
                self._on_console_notice(p.body, via)
            elif p.kind == "text":
                self._autotest.on_text(line)
                got = self._recipe_parser.feed(line)
                if got:
                    self._store.set_board(*got)
            elif p.kind == "json":
                got = rc.from_recipe_json(p.data)     # printed by ba+run=1,<n>,0
                if got and len(got[1]) == len(rc.FIELDS):
                    self._store.set_board(*got)
                    self._store.set_active(got[0])
            if rec:
                rec.add_text(ts, "rx", line)
        self._console.append_rx(ts, line if via == "serial" else f"[MQTT] {line}", p.kind)

    def _handle_response(self, t: str, d: dict[str, Any]) -> None:
        ok = bool(d.get("ok"))
        if not ok:
            self._console.append_info(f"{t} failed: {d.get('err', '?')}")
        if t == "hello.r" and ok:
            first = not self._proto_ok
            self._proto_ok = True
            hw = d.get("hw") or {}
            self._hw.set_hw(hw if hw else ({"mode": "nohw"} if d.get("mcu_only") else {}))
            mode = f" | I/O {hw.get('mode')}" if hw else (" MCU_ONLY" if d.get("mcu_only") else "")
            self._stream.set_proto_info(f"프로토콜 v{d.get('proto')}  |  fw {d.get('fw')} ({d.get('build', '?')}){mode}"
                                        f"  |  {d.get('baud')} bps  |  링크 {self._mode}")
            reset = f"  리셋 원인 {d['reset']}" if d.get("reset") else ""
            self._console.append_info(f"보드 펌웨어: {d.get('fw')}  빌드 {d.get('build', '?')}{reset}")
            self._show_fw(d.get("fw"), str(d.get("build", "")))
            self._stream.set_rates(d)
            self._stream.set_streams(d)
            con = d.get("console") or {}
            self._board_mqtt_up = bool(con.get("mqtt_connected"))
            if con.get("base"):
                self._board_base = str(con["base"])
            if first or self._mode == "serial":
                self._config.recipe.read_all()
                for i, page in enumerate(self._algo.values()):
                    QtCore.QTimer.singleShot(1500 + 300 * i, page.read)
                self._net.read()          # reply may start the MQTT switch
            self._send_manual_hold()      # board rebooted / reconnected: renew the hold
            # Turn on the in/out streams by default; leave the legacy status as the board has it.
            if not (d.get("in") and d.get("out")):
                self.send_request("stream", {"in": True, "out": True})
        elif t in ("cfg.net.get.r", "cfg.net.set.r"):
            self._net.handle_response(t, d)
            if t == "cfg.net.get.r" and ok:
                self._board_mqtt_up = bool(d.get("mqtt_connected")) or self._board_mqtt_up
                self._maybe_switch_to_mqtt("board MQTT connected")
            if t == "cfg.net.set.r" and ok and d.get("reboot"):
                self._after_reboot()
        elif t == "manual.r":
            if not ok and self._op.manual_on:
                self._op.set_hold_unsupported()
                self._console.append_info("이 펌웨어는 수동 출력 유지(manual)를 지원하지 않습니다: "
                                          "IDLE_WAIT에서 IGNITOR·LIQ_PUMP가 계속 꺼집니다. 펌웨어를 업데이트하세요")
        elif t in ("hw.get.r", "hw.attach.r", "hw.set.r"):
            self._hw.handle_response(t, d)
        elif t == "sys.reboot.r" and ok:
            self._after_reboot()
        elif t in ("algo.get.r", "algo.set.r", "algo.reset.r"):
            page = self._algo.get(str(d.get("stage", "")))
            if page is not None:
                page.handle_response(t, d)
            elif not ok:
                for page in self._algo.values():
                    page.handle_response(t, d)
        elif t == "run.skip.r":
            if ok:
                to = d.get("to")
                self._console.append_info(f"단계 넘기기 (시험용): {d.get('from')} → {to} {ch.STATE_NAMES.get(to, '')}")
            else:
                why = {"NOT_RUNNING": "운전 중인 단계가 아님", "NOT_SUPPORTED": "OIL 모드는 지원하지 않음",
                       "UNKNOWN_TYPE": "보드 펌웨어가 지원하지 않음 (F/W 업데이트 필요)"}.get(str(d.get("err")), "")
                self._console.append_info(f"단계 넘기기 실패: {d.get('err')} {why}")
        elif t == "err.clear.r" and ok:
            self._console.append_info(f"보드 에러 기록 삭제 ({d.get('cleared', 0)}건)")
        elif t == "stream.r":
            self._stream.set_streams(d)
        elif t in ("cfg.rate.get.r", "cfg.rate.set.r"):
            self._stream.set_rates(d)
            if t == "cfg.rate.set.r" and ok:
                saved = " (보드에 저장됨)" if d.get("saved") else ""
                self._console.append_info(f"rate: in {d.get('in_ms')} ms, out {d.get('out_ms')} ms{saved}")

    def _after_reboot(self) -> None:
        self._console.append_info(f"board rebooting, hello again in {REBOOT_REHELLO_MS} ms")
        self._proto_ok = False
        if self._mode == "mqtt":
            # The board restarts on Serial (MQTT comes back later): go to Serial right away.
            self._fallback_to_serial("board reboot")
            return
        QtCore.QTimer.singleShot(REBOOT_REHELLO_MS, self._rehello)

    def _rehello(self) -> None:
        if self._link_ready():
            self.send_request("hello", {})
            QtCore.QTimer.singleShot(HELLO_TIMEOUT_MS, self._check_hello)

    def _drain(self) -> None:
        q = self._link.events
        for _ in range(MAX_EVENTS_PER_TICK):
            try:
                ev = q.get_nowait()
            except queue.Empty:
                break
            if ev.kind == "line":
                self.handle_line(ev.ts, ev.text, "serial")
            elif ev.kind == "error":
                if self._mode == "serial" and self._session:
                    self.disconnect_port(ev.text)
                    QtWidgets.QMessageBox.warning(self, "연결 끊김", ev.text)
        self._drain_mqtt()

    def _drain_mqtt(self) -> None:
        q = self._bmq.events
        for _ in range(MAX_EVENTS_PER_TICK):
            try:
                ev = q.get_nowait()
            except queue.Empty:
                return
            if ev.kind == "state":
                self._bmq_state = ev.text
                if not self._session:
                    continue
                if ev.text == "connected" and self._mode == "switching":
                    self._send_bmq_hello()  # board answers on Console/Out and switches its output to MQTT
                elif ev.text == "refused" and self._origin == "mqtt":
                    # wrong user/password: retrying would never succeed
                    self.disconnect_port("브로커가 접속 거부")
                    QtWidgets.QMessageBox.warning(self, "MQTT 접속 거부",
                                                  "브로커가 접속을 거부했습니다.\nMQTT 탭 '접속 설정'의 사용자 ID / "
                                                  "비밀번호를 확인하세요.")
                    return
                elif ev.text == "refused" and self._mode == "mqtt":
                    self._fallback_to_serial(f"broker {ev.text}")
                self._update_mode_ui()
                # "error" in mqtt mode: paho reconnects within a few seconds (subscriptions are
                # restored in MqttLink._on_connect); MQTT_STALE_S in _tick_link decides the fallback.
            elif ev.kind == "log":
                self._console.append_info(f"[MQTT] {ev.text}")
            elif ev.kind == "message" and self._mode in ("switching", "mqtt") and self._session \
                    and ev.topic == f"{self._bmq_base}/Console/Out":   # not a line left from the previous board
                self._bmq_last_rx = ev.ts
                if self._mode == "switching":
                    self._switch_done()
                for line in ev.payload.decode("utf-8", errors="replace").splitlines():
                    if line.strip():
                        self.handle_line(ev.ts, line, "mqtt")

    # ------------------------------------------------------------------ 1 s tick
    def _fmt_stream(self, label: str, s: StreamStats, now: float, with_lost: bool) -> str:
        age = s.age(now)
        if age is None or age > STALE_SEC:
            return f"{label} -"
        lost = f" 유실 {s.lost}" if with_lost else ""
        return f"{label} {s.rate(now):.1f}Hz{lost}"

    def _tick_link(self, now: float) -> None:
        if self._disc_until:
            self._drain_discover(now)
        if not self._session:
            return
        if self._mode == "switching" and self._origin == "mqtt":
            # no Serial to fall back to: keep asking until the board answers
            if self._bmq.connected and now - self._bmq_last_ping >= MQTT_HELLO_RETRY_S:
                self._send_bmq_hello()
            if now > self._switch_deadline and not self._wait_warned:
                self._wait_warned = True
                self._console.append_info(
                    f"{MQTT_SWITCH_TIMEOUT_S}초 동안 {self._bmq_base} 응답 없음 (broker {self._bmq_state}) — "
                    f"장비 전원 / WiFi·MQTT 연결 / 장비 번호를 확인하세요. 계속 재시도합니다.")
                self._update_mode_ui()
        elif self._mode == "switching" and now > self._switch_deadline:
            self._abort_switch(f"{MQTT_SWITCH_TIMEOUT_S}초 안에 Console/Out 응답 없음 (broker {self._bmq_state})")
        elif self._mode == "mqtt":
            if now - self._bmq_last_rx > MQTT_STALE_S:
                self._fallback_to_serial(f"{MQTT_STALE_S}초 동안 수신 없음")
            elif self._bmq.connected and now - self._bmq_last_ping >= MQTT_PING_S:
                self._bmq_last_ping = now
                self._req_id += 1
                self._bmq.publish(f"{self._bmq_base}/Console/In", make_request("ping", None, self._req_id))
        elif self._mode == "serial" and self._session and self._board_mqtt_up and now >= self._mqtt_cooldown_until \
                and self._mqtt_cooldown_until > 0:
            self._mqtt_cooldown_until = 0.0
            self._maybe_switch_to_mqtt("retry")

    def _tick_1s(self) -> None:
        if self._recorder:
            self._recorder.flush()
        now = time.time()
        self._tick_link(now)
        st_age = self._stats["status"].age(now)
        self._op.legacy_active = st_age is not None and st_age < STALE_SEC
        if not self._session:
            self._sb_rx.setText("")
            return
        text = "  |  ".join([
            self._fmt_stream("입력", self._stats["in"], now, True),
            self._fmt_stream("출력", self._stats["out"], now, True),
            self._fmt_stream("상세 상태", self._stats["status"], now, False),
        ])
        self._stream.set_stats(text)
        any_recent = any((a := s.age(now)) is not None and a < STALE_SEC for s in self._stats.values())
        self._sb_rx.setText(text if any_recent else "수신 데이터 없음 (속도·펌웨어 확인)")
        self._sb_rx.setStyleSheet("" if any_recent else f"color:{theme.ERR};")

    def closeEvent(self, e) -> None:
        if self._session:
            self.disconnect_port("종료")      # direct mqtt: also turns the board's streams off
        self._mqtt.shutdown()
        self._disc.disconnect()
        self._bmq.disconnect()
        self._link.close()
        self._stop_recorder()
        super().closeEvent(e)
