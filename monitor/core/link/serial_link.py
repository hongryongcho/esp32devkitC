"""Serial link: reads text lines from the board on a background thread.

Qt-free on purpose so the same link can be used by a headless runner.
The UI drains `events` from its own timer.
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass

import serial
from serial.tools import list_ports


@dataclass
class LinkEvent:
    kind: str        # "line" | "error" | "closed"
    ts: float        # PC epoch seconds when received
    text: str


def list_serial_ports() -> list[tuple[str, str]]:
    """Return [(device, description)] sorted by device name."""
    return sorted((p.device, p.description) for p in list_ports.comports())


class SerialLink:
    def __init__(self) -> None:
        self._ser: serial.Serial | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._tx_lock = threading.Lock()
        self.events: "queue.Queue[LinkEvent]" = queue.Queue()
        self.port = ""
        self.baud = 0

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def open(self, port: str, baud: int) -> None:
        if self.is_open:
            self.close()
        ser = serial.Serial()
        ser.port = port
        ser.baudrate = baud
        ser.timeout = 0.05
        # DTR/RTS low before open: opening the port must not reset the ESP32
        # (same as monitor_dtr=0 / monitor_rts=0 in platformio.ini).
        ser.dtr = False
        ser.rts = False
        ser.open()
        self._ser = ser
        self.port, self.baud = port, baud
        self._stop.clear()
        self._thread = threading.Thread(target=self._rx_loop, name="serial-rx", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._ser is not None:
            try:
                self._ser.close()
            except serial.SerialException:
                pass
            self._ser = None

    def send_line(self, text: str) -> None:
        """Send one command line terminated by LF (firmware accepts CR or LF)."""
        if not self.is_open:
            raise RuntimeError("serial port is not open")
        with self._tx_lock:
            self._ser.write((text.rstrip("\r\n") + "\n").encode("utf-8"))

    def _rx_loop(self) -> None:
        buf = bytearray()
        ser = self._ser
        try:
            while not self._stop.is_set():
                chunk = ser.read(ser.in_waiting or 1)
                if not chunk:
                    continue
                buf.extend(chunk)
                while True:
                    nl = buf.find(b"\n")
                    if nl < 0:
                        break
                    raw = bytes(buf[:nl])
                    del buf[: nl + 1]
                    line = raw.decode("utf-8", errors="replace").rstrip("\r")
                    if line:
                        self.events.put(LinkEvent("line", time.time(), line))
                # Guard against a peer that never sends LF.
                if len(buf) > 65536:
                    self.events.put(LinkEvent("line", time.time(), buf.decode("utf-8", "replace")))
                    buf.clear()
        except (serial.SerialException, OSError) as exc:
            self.events.put(LinkEvent("error", time.time(), str(exc)))
            return
        self.events.put(LinkEvent("closed", time.time(), ""))
