"""WiFi / MQTT settings page (JSON protocol cfg.net.get / cfg.net.set, src/SerialProtocol.cpp).

Field sizes follow WiFiConfig in src/ConfigManager.h (C strings, so max length = size - 1 bytes).
The board applies WiFi/MQTT settings at boot, so saving offers a reboot.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PySide6 import QtCore, QtWidgets

from ui import theme

# key, label, max bytes, secret
TEXT_FIELDS = {
    "ssid": ("SSID", 31, False),
    "wifi_pass": ("비밀번호", 31, True),
    "mqtt_server": ("브로커 주소", 63, False),
    "mqtt_user": ("사용자 ID", 31, False),
    "mqtt_pass": ("비밀번호", 31, True),
    "mqtt_client_id": ("Client ID", 31, False),
    "sub_topic": ("Log 구독 토픽", 63, False),
    "cmd_topic": ("Cmd 구독 토픽", 63, False),
    "pub_topic": ("Status 발행 토픽", 63, False),
    "mqtt_path": ("WebSocket 경로", 47, False),
}
TOPIC_KEYS = ("sub_topic", "cmd_topic", "pub_topic")
SETTING_KEYS = list(TEXT_FIELDS) + ["mqtt_port", "mqtt_mode", "mqtt_dev_no", "mqtt_enabled",
                                    "mqtt_transport", "mqtt_version"]

# transport key -> (label, URL scheme, standard port)
TRANSPORTS = {
    "tcp": ("mqtt://  (TCP)", "mqtt", 1883),
    "tls": ("mqtts://  (TLS)", "mqtts", 8883),
    "ws": ("ws://  (WebSocket)", "ws", 80),
    "wss": ("wss://  (WebSocket + TLS)", "wss", 443),
}
VERSIONS = ["3.1.1", "3.1"]

# Factory broker settings — same as DEFAULT_MQTT_* in src/ConfigManager.h. Used when the
# board does not report "mqtt_defaults" (cfg.net.get).
MQTT_DEFAULTS = {"mqtt_server": "mqtt.batagota.com", "mqtt_transport": "wss", "mqtt_port": 443,
                 "mqtt_path": "/mqtt-ws", "mqtt_version": "3.1.1", "mqtt_user": "", "mqtt_pass": ""}


def broker_url(v: dict[str, Any]) -> str:
    t = v.get("mqtt_transport", "tcp")
    scheme = TRANSPORTS.get(t, TRANSPORTS["tcp"])[1]
    path = (v.get("mqtt_path") or "/") if t in ("ws", "wss") else ""
    return f"{scheme}://{v.get('mqtt_server', '')}:{v.get('mqtt_port', '')}{path}"


LABELS = {**{k: v[0] for k, v in TEXT_FIELDS.items()}, "mqtt_transport": "프로토콜", "mqtt_version": "MQTT 버전",
          "mqtt_port": "포트", "mqtt_mode": "모드", "mqtt_dev_no": "장치 번호", "mqtt_enabled": "MQTT 사용"}


PRESET_SLOTS = 3
PRESET_FILE = Path(__file__).resolve().parents[1] / "config" / "net_presets.json"


class PresetStore:
    """PC-side network presets (slot 1..3), kept in monitor/config/net_presets.json.

    Each preset holds every setting key (WiFi + MQTT, passwords included) plus name/saved/source.
    """

    def __init__(self, path: Path = PRESET_FILE) -> None:
        self.path = path
        self.slots: dict[int, dict[str, Any]] = {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            for k, v in raw.get("presets", {}).items():
                if str(k).isdigit() and 1 <= int(k) <= PRESET_SLOTS and isinstance(v, dict):
                    self.slots[int(k)] = v
        except (OSError, ValueError):
            pass

    def save(self, slot: int, name: str, values: dict[str, Any], source: str) -> None:
        self.slots[slot] = {"name": name, "saved": time.strftime("%Y-%m-%d %H:%M"), "source": source,
                            "values": {k: values[k] for k in SETTING_KEYS if k in values}}
        self._write()

    def delete(self, slot: int) -> None:
        self.slots.pop(slot, None)
        self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"note": "BATAGOTA monitor network presets (passwords in plain text)",
                "presets": {str(k): v for k, v in sorted(self.slots.items())}}
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def derived_topics(mode: str, no: int) -> dict[str, str]:
    """Same as the AP portal (WiFiManager.cpp handleSave)."""
    return {"sub_topic": f"BAGO/{mode}{no}/Log", "cmd_topic": f"BAGO/{mode}{no}/Cmd",
            "pub_topic": f"BAGO/{mode}{no}/Status"}


class NetworkPage(QtWidgets.QWidget):
    request = QtCore.Signal(str, dict)

    def __init__(self) -> None:
        super().__init__()
        self._board: dict[str, Any] = {}
        self._connected = False
        self._supported: bool | None = None
        self._loading = False

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        head = theme.card()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(16, 12, 16, 12)
        t = QtWidgets.QVBoxLayout()
        t.addWidget(theme.label("WiFi / MQTT", "h1"))
        t.addWidget(theme.label("보드에 저장되는 네트워크 설정입니다. WiFi·MQTT 연결은 부팅 시 적용되므로 "
                                "저장 후 재부팅이 필요합니다.", "muted"))
        hl.addLayout(t, 1)
        self._presets = PresetStore()
        self._b_defaults = QtWidgets.QPushButton("프리셋 / 기본값")
        self._b_defaults.setToolTip("MQTT 기본값 또는 저장한 프리셋 1~3을 불러오거나, 현재 값을 프리셋으로 저장합니다.\n"
                                    "불러온 값은 [저장 후 재부팅]을 눌러야 보드에 기록됩니다.")
        self._preset_menu = QtWidgets.QMenu(self._b_defaults)
        self._preset_menu.aboutToShow.connect(self._build_preset_menu)
        self._b_defaults.setMenu(self._preset_menu)
        self._b_read = QtWidgets.QPushButton("보드에서 읽기")
        self._b_read.clicked.connect(self.read)
        hl.addWidget(self._b_defaults)
        hl.addWidget(self._b_read)
        root.addWidget(head)
        self._defaults = dict(MQTT_DEFAULTS)

        self._w: dict[str, QtWidgets.QWidget] = {}
        body = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)

        # ---- WiFi ----
        g_wifi = QtWidgets.QGroupBox("WiFi")
        fw = QtWidgets.QFormLayout(g_wifi)
        fw.setLabelAlignment(QtCore.Qt.AlignRight)
        for k in ("ssid", "wifi_pass"):
            fw.addRow(TEXT_FIELDS[k][0], self._text(k))
        self._wifi_state = theme.label("-", "muted")
        fw.addRow("상태", self._wifi_state)
        grid.addWidget(g_wifi, 0, 0)

        # ---- MQTT broker ----
        g_mq = QtWidgets.QGroupBox("MQTT 브로커")
        fm = QtWidgets.QFormLayout(g_mq)
        fm.setLabelAlignment(QtCore.Qt.AlignRight)
        en = QtWidgets.QCheckBox("MQTT 사용 (부팅 시 연결, 로그 발행)")
        en.toggled.connect(self._on_changed)
        self._w["mqtt_enabled"] = en
        fm.addRow("사용", en)
        tr = QtWidgets.QComboBox()
        for key, (label, _, _) in TRANSPORTS.items():
            tr.addItem(label, key)
        tr.currentIndexChanged.connect(self._on_transport)
        self._w["mqtt_transport"] = tr
        self._prev_transport = "tcp"
        fm.addRow("프로토콜", tr)
        fm.addRow(TEXT_FIELDS["mqtt_server"][0], self._text("mqtt_server"))
        port = QtWidgets.QSpinBox()
        port.setRange(1, 65535)
        port.valueChanged.connect(self._on_changed)
        self._w["mqtt_port"] = port
        fm.addRow("포트", port)
        fm.addRow(TEXT_FIELDS["mqtt_path"][0], self._text("mqtt_path"))
        self._w["mqtt_path"].setPlaceholderText("예: /mqtt-ws  (ws / wss 에서만 사용)")
        ver = QtWidgets.QComboBox()
        for v in VERSIONS:
            ver.addItem(v, v)
        ver.currentIndexChanged.connect(self._on_changed)
        self._w["mqtt_version"] = ver
        fm.addRow("MQTT 버전", ver)
        for k in ("mqtt_user", "mqtt_pass", "mqtt_client_id"):
            fm.addRow(TEXT_FIELDS[k][0], self._text(k))
        self._w["mqtt_user"].setPlaceholderText("비워두면 인증 없음")
        self._url = theme.label("", "muted")
        self._url.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        fm.addRow("접속 URL", self._url)
        self._mqtt_state = theme.label("-", "muted")
        fm.addRow("상태", self._mqtt_state)
        grid.addWidget(g_mq, 0, 1, 2, 1)

        # ---- device / topics ----
        g_tp = QtWidgets.QGroupBox("장치 ID / 토픽")
        ft = QtWidgets.QFormLayout(g_tp)
        ft.setLabelAlignment(QtCore.Qt.AlignRight)
        mode = QtWidgets.QComboBox()
        mode.setEditable(True)
        mode.addItems(["M", "P", "E"])
        mode.lineEdit().setMaxLength(1)
        mode.currentTextChanged.connect(self._on_changed)
        self._w["mqtt_mode"] = mode
        ft.addRow("모드", mode)
        dev = QtWidgets.QSpinBox()
        dev.setRange(0, 999)
        dev.valueChanged.connect(self._on_changed)
        self._w["mqtt_dev_no"] = dev
        ft.addRow("장치 번호", dev)
        self._auto = QtWidgets.QCheckBox("모드·장치 번호로 토픽 자동 생성 (BAGO/<모드><번호>/…)")
        self._auto.toggled.connect(self._on_changed)
        ft.addRow("", self._auto)
        for k in TOPIC_KEYS:
            ft.addRow(TEXT_FIELDS[k][0], self._text(k))
        note = theme.label("※ 펌웨어는 Status 발행 시 BAGO/<모드><번호>/Status 를 사용하며, "
                           "BAGO 가 들어간 발행 토픽은 부팅 시 이 형식으로 다시 맞춰집니다.", "muted")
        note.setWordWrap(True)
        ft.addRow("", note)
        grid.addWidget(g_tp, 1, 0)
        grid.setRowStretch(2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        foot = theme.card()
        fl = QtWidgets.QHBoxLayout(foot)
        fl.setContentsMargins(16, 10, 16, 10)
        self._msg = QtWidgets.QLabel("")
        self._msg.setWordWrap(True)
        fl.addWidget(self._msg, 1)
        b_load = QtWidgets.QPushButton("파일 불러오기…")
        b_load.clicked.connect(self._load_file)
        b_save = QtWidgets.QPushButton("파일로 저장…")
        b_save.clicked.connect(self._save_file)
        self._b_revert = QtWidgets.QPushButton("되돌리기")
        self._b_revert.clicked.connect(lambda: self.set_board(self._board))
        self._b_reboot = QtWidgets.QPushButton("재부팅")
        self._b_reboot.clicked.connect(self._reboot)
        self._b_save = QtWidgets.QPushButton("저장")
        self._b_save.clicked.connect(lambda: self._apply(reboot=False))
        self._b_save_reboot = QtWidgets.QPushButton("저장 후 재부팅")
        self._b_save_reboot.setObjectName("primary")
        self._b_save_reboot.clicked.connect(lambda: self._apply(reboot=True))
        for b in (b_load, b_save, self._b_revert, self._b_reboot, self._b_save, self._b_save_reboot):
            fl.addWidget(b)
        root.addWidget(foot)
        self._refresh()

    # ------------------------------------------------------------------ widgets
    def _text(self, key: str) -> QtWidgets.QWidget:
        _, n, secret = TEXT_FIELDS[key]
        e = QtWidgets.QLineEdit()
        e.setPlaceholderText(f"최대 {n} byte")
        e.textChanged.connect(self._on_changed)
        self._w[key] = e
        if not secret:
            return e
        e.setEchoMode(QtWidgets.QLineEdit.Password)
        box = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(e, 1)
        show = QtWidgets.QCheckBox("보기")
        show.toggled.connect(lambda on: e.setEchoMode(QtWidgets.QLineEdit.Normal if on
                                                     else QtWidgets.QLineEdit.Password))
        lay.addWidget(show)
        return box

    def _get(self, key: str) -> Any:
        w = self._w[key]
        if isinstance(w, QtWidgets.QLineEdit):
            return w.text()
        if isinstance(w, QtWidgets.QSpinBox):
            return int(w.value())
        if isinstance(w, QtWidgets.QCheckBox):
            return bool(w.isChecked())
        if not w.isEditable():
            return w.currentData()
        return w.currentText().strip()

    def _set(self, key: str, v: Any) -> None:
        w = self._w[key]
        w.blockSignals(True)
        if isinstance(w, QtWidgets.QLineEdit):
            w.setText(str(v))
        elif isinstance(w, QtWidgets.QSpinBox):
            w.setValue(int(v))
        elif isinstance(w, QtWidgets.QCheckBox):
            w.setChecked(bool(v))
        elif not w.isEditable():
            i = w.findData(v)
            if i >= 0:
                w.setCurrentIndex(i)
        else:
            w.setCurrentText(str(v))
        w.blockSignals(False)

    def board_values(self) -> dict[str, Any]:
        """Settings as last read from the board (cfg.net.get), not the form."""
        return dict(self._board)

    def values(self) -> dict[str, Any]:
        v = {k: self._get(k) for k in SETTING_KEYS}
        if self._auto.isChecked():
            v.update(derived_topics(v["mqtt_mode"] or "M", v["mqtt_dev_no"]))
        return v

    # ------------------------------------------------------------------ board io
    def set_connected(self, on: bool) -> None:
        self._connected = on
        if not on:
            self._supported = None
        self._refresh()

    def read(self) -> None:
        if self._connected:
            self.request.emit("cfg.net.get", {})

    def set_board(self, d: dict[str, Any]) -> None:
        self._supported = True
        if isinstance(d.get("mqtt_defaults"), dict):
            self._defaults = {**MQTT_DEFAULTS, **d["mqtt_defaults"]}
        self._board = {k: d[k] for k in SETTING_KEYS if k in d}
        self._loading = True
        for k, v in self._board.items():
            self._set(k, v)
        self._auto.blockSignals(True)
        self._auto.setChecked(bool(self._board) and all(
            self._board.get(k) == v for k, v in derived_topics(str(self._board.get("mqtt_mode", "")),
                                                               int(self._board.get("mqtt_dev_no", 0))).items()))
        self._auto.blockSignals(False)
        self._prev_transport = self._get("mqtt_transport")
        self._loading = False
        wifi = "연결됨" if d.get("wifi_connected") else "연결 안 됨"
        if d.get("wifi_connected"):
            wifi += f"  ·  IP {d.get('ip')}  ·  RSSI {d.get('rssi')} dBm"
        self._wifi_state.setText(wifi)
        self._mqtt_state.setText("브로커 연결됨" if d.get("mqtt_connected") else "브로커 연결 안 됨")
        self._refresh()

    def handle_response(self, t: str, d: dict[str, Any]) -> None:
        ok = bool(d.get("ok"))
        if not ok and d.get("err") == "UNKNOWN_TYPE":
            self._supported = False
            self._refresh()
            return
        if any(k in d for k in SETTING_KEYS):
            self.set_board(d)
        if t == "cfg.net.set.r":
            if ok:
                tail = " — 보드 재부팅 중… (잠시 후 자동으로 다시 연결합니다)" if d.get("reboot") else \
                    " — 재부팅 후 적용됩니다"
                self._set_msg("보드에 저장됨" + tail, theme.OK)
            else:
                label = LABELS.get(d.get("field", ""), d.get("field", "?"))
                self._set_msg(f"저장 실패: {d.get('err')} ({label})", theme.ERR)

    # ------------------------------------------------------------------ ui state
    def _changes(self) -> dict[str, Any]:
        if not self._board:
            return {}
        cur = self.values()
        return {k: v for k, v in cur.items() if k in self._board and self._board.get(k) != v}

    def _problems(self) -> list[str]:
        out = []
        v = self.values()
        for k, (label, n, _) in TEXT_FIELDS.items():
            if len(str(v[k]).encode("utf-8")) > n:
                out.append(f"{label}: {n} byte 초과")
        m = v["mqtt_mode"]
        if len(m) != 1 or not m.isalnum():
            out.append("모드는 영문/숫자 1글자")
        if v["mqtt_path"] and not v["mqtt_path"].startswith("/"):
            out.append("WebSocket 경로는 / 로 시작")
        if self._board and "mqtt_transport" not in self._board and \
                (v["mqtt_transport"] != "tcp" or v["mqtt_version"] != "3.1.1"):
            out.append("보드 펌웨어가 TLS/WebSocket·버전 설정을 지원하지 않습니다 (펌웨어 업데이트 필요)")
        return out

    def _on_changed(self, *_: Any) -> None:
        if self._loading:
            return
        auto = self._auto.isChecked()
        if auto:
            v = self.values()
            self._loading = True
            for k in TOPIC_KEYS:
                self._set(k, v[k])
            self._loading = False
        for k in TOPIC_KEYS:
            self._w[k].setReadOnly(auto)
        self._refresh()

    def _on_transport(self, *_: Any) -> None:
        """Switch the port along with the transport when it was the previous standard port."""
        new = self._get("mqtt_transport")
        if not self._loading:
            old_std = TRANSPORTS.get(self._prev_transport, TRANSPORTS["tcp"])[2]
            if self._get("mqtt_port") == old_std:
                self._loading = True
                self._set("mqtt_port", TRANSPORTS[new][2])
                self._loading = False
        self._prev_transport = new
        self._on_changed()

    def _load_mqtt_defaults(self) -> None:
        self._fill(self._defaults, "MQTT 기본값")

    def _fill(self, values: dict[str, Any], what: str) -> None:
        """Put values into the form (board is not touched until the user saves)."""
        self._loading = True
        for k, v in values.items():
            if k in self._w:
                self._set(k, v)
        self._prev_transport = self._get("mqtt_transport")
        self._loading = False
        if "sub_topic" in values:   # preset carries its own topics: follow them, not the auto rule
            self._auto.blockSignals(True)
            v = self.values()
            self._auto.setChecked(all(values.get(k) == t for k, t in
                                      derived_topics(v["mqtt_mode"], v["mqtt_dev_no"]).items()))
            self._auto.blockSignals(False)
        self._on_changed()
        if not self._problems():
            self._set_msg(f"{what}을(를) 불러왔습니다 ({broker_url(self.values())}) — [저장 후 재부팅]으로 보드에 기록하세요.",
                          theme.ACCENT)
            self._refresh()

    # ------------------------------------------------------------------ presets
    def _preset_label(self, slot: int) -> str:
        p = self._presets.slots.get(slot)
        if not p:
            return f"프리셋 {slot}  (비어 있음)"
        v = p.get("values", {})
        return f"프리셋 {slot} · {p.get('name', '')}  —  {broker_url(v)}  ·  SSID {v.get('ssid', '-')}  ({p.get('saved', '')})"

    def _build_preset_menu(self) -> None:
        m = self._preset_menu
        m.clear()
        m.addSection("불러오기")
        m.addAction(f"MQTT 기본값  —  {broker_url(self._defaults)}", self._load_mqtt_defaults)
        for slot in range(1, PRESET_SLOTS + 1):
            a = m.addAction(self._preset_label(slot), lambda s=slot: self._load_preset(s))
            a.setEnabled(slot in self._presets.slots)
        m.addSection("저장")
        sub_b = m.addMenu("보드에서 읽은 값을 프리셋으로 저장")
        sub_b.setEnabled(bool(self._board))
        sub_c = m.addMenu("현재 입력값을 프리셋으로 저장")
        for slot in range(1, PRESET_SLOTS + 1):
            sub_b.addAction(self._preset_label(slot), lambda s=slot: self._save_preset(s, from_board=True))
            sub_c.addAction(self._preset_label(slot), lambda s=slot: self._save_preset(s, from_board=False))
        sub_d = m.addMenu("프리셋 삭제")
        sub_d.setEnabled(bool(self._presets.slots))
        for slot in sorted(self._presets.slots):
            sub_d.addAction(self._preset_label(slot), lambda s=slot: self._delete_preset(s))
        m.addSeparator()
        m.addAction(f"프리셋 파일 위치: {self._presets.path}").setEnabled(False)

    def _load_preset(self, slot: int) -> None:
        p = self._presets.slots.get(slot)
        if p:
            self._fill(p.get("values", {}), f"프리셋 {slot} ({p.get('name', '')})")

    def _save_preset(self, slot: int, from_board: bool) -> None:
        values = dict(self._board) if from_board else self.values()
        old = self._presets.slots.get(slot)
        if old and QtWidgets.QMessageBox.question(
                self, "프리셋 저장", f"프리셋 {slot} ({old.get('name', '')})을(를) 덮어쓸까요?") != QtWidgets.QMessageBox.Yes:
            return
        default = old.get("name", "") if old else (values.get("mqtt_server") or f"프리셋 {slot}")
        name, ok = QtWidgets.QInputDialog.getText(self, "프리셋 저장", f"프리셋 {slot} 이름:", text=default)
        if not ok:
            return
        self._presets.save(slot, name.strip() or f"프리셋 {slot}", values, "board" if from_board else "form")
        self._set_msg(f"프리셋 {slot} 저장됨 ({'보드 값' if from_board else '입력값'}, {broker_url(values)}) — "
                      f"비밀번호 포함, {self._presets.path.name}", theme.OK)

    def _delete_preset(self, slot: int) -> None:
        if QtWidgets.QMessageBox.question(self, "프리셋 삭제", f"{self._preset_label(slot)}\n\n삭제할까요?") \
                == QtWidgets.QMessageBox.Yes:
            self._presets.delete(slot)
            self._set_msg(f"프리셋 {slot} 삭제됨", theme.MUTED)

    def _refresh(self) -> None:
        ch = self._changes()
        for k, w in self._w.items():
            mod = k in ch
            if bool(w.property("modified")) != mod:
                w.setProperty("modified", mod)
                theme.repolish(w)
        v = self.values()
        self._url.setText(broker_url(v))
        self._w["mqtt_path"].setEnabled(v["mqtt_transport"] in ("ws", "wss"))
        probs = self._problems()
        can = self._connected and bool(self._supported) and not probs
        self._b_read.setEnabled(self._connected)
        self._b_defaults.setEnabled(True)
        self._b_save.setEnabled(can and bool(ch))
        self._b_save_reboot.setEnabled(can)
        self._b_reboot.setEnabled(self._connected and bool(self._supported))
        self._b_revert.setEnabled(bool(ch))
        if self._msg.property("sticky") is True:
            self._msg.setProperty("sticky", False)
            return
        if not self._connected:
            self._set_msg("연결 안 됨 — 연결하면 보드 설정을 자동으로 읽습니다.", theme.MUTED, sticky=False)
        elif self._supported is False:
            self._set_msg("보드 펌웨어가 WiFi/MQTT 설정 명령(cfg.net.*)을 지원하지 않습니다 — 펌웨어를 업데이트하세요.",
                          theme.ERR, sticky=False)
        elif probs:
            self._set_msg("  ·  ".join(probs), theme.ERR, sticky=False)
        elif not self._board:
            self._set_msg("보드 설정을 읽는 중…", theme.WARN, sticky=False)
        elif ch:
            self._set_msg(f"변경 {len(ch)}개 — 저장 후 재부팅해야 적용됩니다.", theme.WARN, sticky=False)
        else:
            self._set_msg("보드 설정과 동일", theme.MUTED, sticky=False)

    def _set_msg(self, text: str, color: str, sticky: bool = True) -> None:
        self._msg.setText(text)
        self._msg.setStyleSheet(f"color:{color};")
        self._msg.setProperty("sticky", sticky)

    # ------------------------------------------------------------------ actions
    def _apply(self, reboot: bool) -> None:
        ch = self._changes()
        d: dict[str, Any] = dict(ch)
        if self._auto.isChecked():
            d["auto_topics"] = True
            for k in TOPIC_KEYS:
                d.pop(k, None)
        if not d and not reboot:
            return
        names = ", ".join(LABELS.get(k, k) for k in ch) or "변경 없음"
        msg = f"보드에 저장할까요?\n\n변경: {names}"
        if reboot:
            msg += "\n\n저장 후 보드가 재부팅됩니다 (운전 중이면 정지됩니다)."
        if QtWidgets.QMessageBox.question(self, "WiFi / MQTT 저장", msg) != QtWidgets.QMessageBox.Yes:
            return
        d["reboot"] = reboot
        self.request.emit("cfg.net.set", d)
        self._set_msg("저장 중…", theme.ACCENT)

    def _reboot(self) -> None:
        if QtWidgets.QMessageBox.question(self, "재부팅", "보드를 재부팅할까요? (운전 중이면 정지됩니다)") \
                == QtWidgets.QMessageBox.Yes:
            self.request.emit("sys.reboot", {})

    def _save_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "네트워크 설정 저장", "net_config.json", "JSON (*.json)")
        if not path:
            return
        Path(path).write_text(json.dumps(self.values(), indent=2, ensure_ascii=False), encoding="utf-8")
        self._set_msg(f"저장됨: {path}  (비밀번호 포함 — 파일 관리에 주의하세요)", theme.OK)

    def _load_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "네트워크 설정 불러오기", "", "JSON (*.json)")
        if not path:
            return
        try:
            obj = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self._set_msg(f"불러오기 실패: {exc}", theme.ERR)
            return
        self._loading = True
        for k in SETTING_KEYS:
            if k in obj:
                self._set(k, obj[k])
        self._loading = False
        self._on_changed()
