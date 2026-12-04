"""Line classifier and request builder for the board's serial output.

Two JSON formats coexist:
  * protocol messages (SIMULATION_DESIGN.md §7): {"v":1,"t":"in"|"out"|"<req>.r",...,"d":{...}}
  * legacy debug status JSON (firmware v2): {"state":..,"name":..,...}  once per second
Anything else is a free-text log line.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

PROTO_VERSION = 1


@dataclass
class Parsed:
    kind: str                       # "in" | "out" | "rsp" | "msg" | "status" | "json" | "text"
    line: str
    data: dict[str, Any] = field(default_factory=dict)   # whole JSON object

    @property
    def t(self) -> str:
        return str(self.data.get("t", ""))

    @property
    def body(self) -> dict[str, Any]:
        d = self.data.get("d")
        return d if isinstance(d, dict) else {}


def parse_line(line: str) -> Parsed:
    s = line.strip()
    if not (s.startswith("{") and s.endswith("}")):
        return Parsed("text", line)
    try:
        obj = json.loads(s)
    except json.JSONDecodeError:
        return Parsed("text", line)
    if not isinstance(obj, dict):
        return Parsed("text", line)
    if "v" in obj and "t" in obj:
        t = str(obj["t"])
        if t in ("in", "out"):
            return Parsed(t, line, obj)
        if t.endswith(".r"):
            return Parsed("rsp", line, obj)
        return Parsed("msg", line, obj)
    # status: firmware v2 {"state":..,"name":..}; current firmware drops "state" (out.st carries it)
    if "name" in obj and ("state" in obj or "rtc_time" in obj):
        return Parsed("status", line, obj)
    return Parsed("json", line, obj)


def make_request(t: str, d: dict[str, Any] | None = None, req_id: int | None = None) -> str:
    msg: dict[str, Any] = {"v": PROTO_VERSION, "t": t}
    if req_id is not None:
        msg["id"] = req_id
    if d:
        msg["d"] = d
    return json.dumps(msg, separators=(",", ":"))


def bits(mask: Any, n: int) -> list[int]:
    try:
        m = int(mask)
    except (TypeError, ValueError):
        return [0] * n
    return [(m >> i) & 1 for i in range(n)]


def in_to_values(d: dict[str, Any]) -> dict[str, list[float]]:
    """Convert an "in" body (integer scaled) to engineering units."""
    def scaled(key: str, div: float) -> list[float]:
        v = d.get(key)
        return [x / div for x in v] if isinstance(v, list) else []
    return {
        "tc": scaled("tc", 10.0),        # 0.1 °C -> °C
        "temp": scaled("it", 10.0),      # 0.1 °C -> °C
        "adc": scaled("ea", 1000.0),     # mV -> V
        "freq": scaled("fq", 1.0),
        "gpi": bits(d.get("gi"), 2),
    }


def out_to_values(d: dict[str, Any]) -> dict[str, Any]:
    return {
        "state": d.get("st"),
        "ig": d.get("ig"),
        "err": d.get("err"),
        "relay": bits(d.get("rl"), 8),
        "fet": bits(d.get("fe"), 8),
        "led": bits(d.get("ld"), 4),
        "gpo": bits(d.get("go"), 2),
        "pwm": d.get("pw", []),
        "ext_dac": d.get("dx", []),
        "int_dac": d.get("di", []),
        "manual_hold": d.get("mh"),      # 1: board holds manual outputs (IDLE_WAIT), None: older firmware
        "algo_active": d.get("am"),      # bit mask of algorithm blocks working now (src/AlgoConfig.h)
        "algo_enabled": d.get("ae"),     # bit mask of algorithm blocks switched on
    }


def flatten(d: dict[str, Any]) -> dict[str, Any]:
    """{"tc":[1,2]} -> {"tc[0]":1, "tc[1]":2}; nested dicts use "a.b"."""
    out: dict[str, Any] = {}
    for k, v in d.items():
        if isinstance(v, list):
            for i, item in enumerate(v):
                out[f"{k}[{i}]"] = item
        elif isinstance(v, dict):
            for kk, vv in flatten(v).items():
                out[f"{k}.{kk}"] = vv
        else:
            out[k] = v
    return out
