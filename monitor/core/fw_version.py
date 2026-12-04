"""Board firmware version check (firmware: src/Version.h, MAJOR.MINOR.PATCH, hello.r "fw").

MIN_FW is the oldest firmware this monitor fully supports; raise it when the monitor starts to
rely on a firmware feature (MINOR bump on the firmware side). SUPPORTED_MAJOR is the firmware
MAJOR this monitor was written for: a newer MAJOR means the monitor needs an update.
"""
from __future__ import annotations

import re

# 2.0.2: firmware rebuilt from the board-verified baseline (c0c44c0) + hello / in-out streams /
# MQTT console / I/O-board probe. Later features (manual output hold "manual" / out.mh, ...) are
# re-added step by step; the monitor already handles a firmware without them (UNKNOWN_TYPE).
MIN_FW = (2, 0, 2)
SUPPORTED_MAJOR = 2

_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


def parse(text: object) -> tuple[int, int, int] | None:
    """'2.1.0', 'v2.0.1' -> (2, 1, 0) / (2, 0, 1); None if no version in it."""
    m = _VER_RE.search(str(text or ""))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)


def fmt(v: tuple[int, int, int]) -> str:
    return ".".join(map(str, v))


def check(text: object) -> tuple[str, str]:
    """-> (level, message). level: "ok" | "old" (update the firmware) | "new" (update the monitor)
    | "unknown" (no version: firmware older than the JSON protocol)."""
    v = parse(text)
    if v is None:
        return "unknown", f"보드 펌웨어 버전을 알 수 없습니다 (이전 펌웨어). {fmt(MIN_FW)} 이상으로 업데이트하세요."
    if v < MIN_FW:
        return "old", (f"보드 펌웨어 {fmt(v)}는 이 모니터가 지원하지 않는 버전입니다. "
                       f"{fmt(MIN_FW)} 이상으로 업데이트하세요.\n"
                       f"(이전 버전에서는 출력 수동 제어 유지 등 일부 기능이 동작하지 않습니다)")
    if v[0] > SUPPORTED_MAJOR:
        return "new", (f"보드 펌웨어 {fmt(v)}는 이 모니터보다 새로운 버전입니다 (주 버전 {v[0]}). "
                       f"모니터 프로그램을 업데이트하세요.")
    return "ok", f"보드 펌웨어 {fmt(v)}"
