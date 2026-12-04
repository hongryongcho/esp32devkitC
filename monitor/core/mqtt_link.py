"""PC-side MQTT client (independent of the board), for checking the broker and watching topics.

Qt-free like core/link/serial_link.py: paho-mqtt runs its own network thread and puts
MqttEvent items into `events`; the UI drains them from a timer.
Transports match the firmware (WiFiConfig::mqttTransport): tcp, tls, ws, wss.
"""
from __future__ import annotations

import queue
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

try:
    import paho.mqtt.client as mqtt
    PAHO_ERROR = ""
except ImportError as exc:          # monitor still runs without MQTT support
    mqtt = None
    PAHO_ERROR = str(exc)


def _patch_paho_ws_masking() -> None:
    """paho-mqtt (<= 2.2.0) answers a server WebSocket PING with an *unmasked* PONG
    (_create_frame(..., do_masking=0)). RFC 6455 §5.1 requires every client frame to be
    masked, so a strict server closes the connection: mqtt.batagota.com pings every ~20 s
    and the monitor got "disconnected (Unspecified error)" 20 s after each connect.
    Clients must always mask, so force it."""
    w = getattr(mqtt, "_WebsocketWrapper", None) if mqtt is not None else None
    orig = getattr(w, "_create_frame", None)
    if orig is None or getattr(orig, "_always_masked", False):
        return

    def _create_frame(self, opcode, data, do_masking=1):
        return orig(self, opcode, data, 1)

    _create_frame._always_masked = True
    w._create_frame = _create_frame


_patch_paho_ws_masking()


@dataclass
class MqttEvent:
    kind: str                 # "state" | "log" | "message"
    ts: float
    text: str = ""
    topic: str = ""
    payload: bytes = b""
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class MqttSettings:
    host: str
    port: int
    transport: str = "wss"        # tcp | tls | ws | wss
    path: str = "/mqtt-ws"
    version: str = "3.1.1"        # 3.1.1 | 3.1
    username: str = ""
    password: str = ""
    client_id: str = ""
    keepalive: int = 30

    def url(self) -> str:
        scheme = {"tcp": "mqtt", "tls": "mqtts", "ws": "ws", "wss": "wss"}.get(self.transport, "mqtt")
        path = (self.path or "/") if self.transport in ("ws", "wss") else ""
        return f"{scheme}://{self.host}:{self.port}{path}"


def default_client_id() -> str:
    return "batagota-monitor-" + uuid.uuid4().hex[:6]


class MqttLink:
    def __init__(self) -> None:
        self.events: "queue.Queue[MqttEvent]" = queue.Queue()
        self._client = None
        self.connected = False
        self.settings: MqttSettings | None = None
        self._subs: set[str] = set()

    @property
    def available(self) -> bool:
        return mqtt is not None

    def _emit(self, kind: str, text: str = "", **kw: Any) -> None:
        self.events.put(MqttEvent(kind, time.time(), text, **kw))

    # ------------------------------------------------------------------ connect
    def connect(self, s: MqttSettings) -> None:
        if mqtt is None:
            raise RuntimeError(f"paho-mqtt not installed: {PAHO_ERROR}")
        self.disconnect()
        self.settings = s
        proto = mqtt.MQTTv31 if s.version == "3.1" else mqtt.MQTTv311
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=s.client_id or default_client_id(),
                        transport="websockets" if s.transport in ("ws", "wss") else "tcp", protocol=proto)
        if s.transport in ("ws", "wss"):
            c.ws_set_options(path=s.path or "/")
        if s.transport in ("tls", "wss"):
            c.tls_set()                       # system CA store, server name verified
        if s.username:
            c.username_pw_set(s.username, s.password or None)
        c.reconnect_delay_set(min_delay=2, max_delay=30)
        c.on_connect = self._on_connect
        c.on_connect_fail = self._on_connect_fail
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        c.on_subscribe = self._on_subscribe
        c.on_log = self._on_log
        self._client = c
        self._emit("log", f"connecting {s.url()}  (MQTT {s.version}, client id {c._client_id.decode()})")
        self._emit("state", "connecting")
        try:
            c.connect_async(s.host, s.port, keepalive=s.keepalive)
            c.loop_start()
        except Exception as exc:                # bad host/port arguments
            self._emit("log", f"connect error: {type(exc).__name__}: {exc}")
            self._emit("state", "error")

    def disconnect(self) -> None:
        c, self._client = self._client, None
        if c is None:
            return
        try:
            c.disconnect()
            c.loop_stop()
        except Exception:
            pass
        self.connected = False
        self._emit("state", "disconnected")

    def subscribe(self, topic: str) -> None:
        self._subs.add(topic)
        if self._client and self.connected:
            self._client.subscribe(topic, 0)

    def unsubscribe_all(self) -> None:
        if self._client and self.connected:
            for t in self._subs:
                self._client.unsubscribe(t)
        self._subs.clear()

    def publish(self, topic: str, payload: str, retain: bool = False, wait: float = 0.0) -> bool:
        """wait > 0: block up to that many seconds until paho has sent it (use before disconnect())."""
        if not (self._client and self.connected):
            return False
        info = self._client.publish(topic, payload.encode("utf-8"), qos=0, retain=retain)
        if wait > 0 and info.rc == 0:
            try:
                info.wait_for_publish(wait)
            except Exception:
                pass
        return info.rc == 0

    # ------------------------------------------------------------------ paho callbacks (network thread)
    def _on_connect(self, client, userdata, flags, rc, props=None) -> None:
        if rc.is_failure:
            self.connected = False
            self._emit("log", f"CONNACK refused: {rc}")
            self._emit("state", "refused", data={"reason": str(rc)})
            return
        self.connected = True
        self._emit("log", f"connected ({rc})")
        self._emit("state", "connected")
        for t in self._subs:
            client.subscribe(t, 0)

    def _on_connect_fail(self, client, userdata) -> None:
        self.connected = False
        self._emit("log", "connection attempt failed (DNS / TCP / TLS / WebSocket handshake), retrying")
        self._emit("state", "error")

    def _on_disconnect(self, client, userdata, flags, rc, props=None) -> None:
        was = self.connected
        self.connected = False
        if self._client is client:
            self._emit("log", f"disconnected ({rc})" + (", retrying" if was else ""))
            self._emit("state", "error" if rc.is_failure else "disconnected")

    def _on_subscribe(self, client, userdata, mid, rcs, props=None) -> None:
        self._emit("log", "subscribe: " + ", ".join(str(r) for r in rcs))

    def _on_message(self, client, userdata, msg) -> None:
        self._emit("message", topic=msg.topic, payload=bytes(msg.payload), data={"retain": msg.retain})

    def _on_log(self, client, userdata, level, buf) -> None:
        # keep only problems; paho's debug chatter (PINGREQ etc.) is noise here
        if mqtt is not None and level in (mqtt.MQTT_LOG_ERR, mqtt.MQTT_LOG_WARNING):
            self._emit("log", f"paho: {buf}")
