"""Automatic board tests, started from the console tab: /test <name> ...

Each test sends commands to the board and checks the answers / streams the monitor already
receives (hello.r, out.rl/fe/go/st, in stream, recipe text). Results are printed as
"[TEST] PASS/FAIL ..." lines and a summary. Works in simulation (no I/O board): the checks use
the firmware's output state (out stream), not physical feedback.

  /test                 help
  /test all             proto recipe gpo fet relay run
  /test relay fet       several tests in a row
  /test stop            abort
"""
from __future__ import annotations

import time
from typing import Any, Callable, Generator

from PySide6 import QtCore

from core import fw_version

TESTS = ["proto", "recipe", "gpo", "fet", "relay", "run", "heat", "skip"]
DESCRIPTIONS = {
    "proto": "hello(펌웨어 버전·I/O 모드), in/out 스트림 수신, cfg.rate / cfg.net / hw.get 응답",
    "recipe": "레시피 읽기 (ba+get=20,0..3,0 → [RECIPE] 출력)",
    "gpo": "GPO 0~1 ON/OFF (ba+set=8) → out.go",
    "fet": "FET 0~7 ON/OFF (ba+set=9) → out.fe, ON 2초 유지 확인",
    "relay": "Relay 0~7 ON/OFF (ba+set=7) → out.rl, ON 2초 유지 확인",
    "run": "대기 → 운전 시작(레시피 0, ba+run=1,0,0) → 승온/조리 진입 → 정지(ba+run=7) → 대기 복귀",
    "heat": "승온: 레시피 0 시작 후 상온에서 승온 유지(바로 통과 안 함), 히터 1·2 함께 ON → 정지",
    "skip": "단계 넘기기(run.skip): 레시피 2(연기 사용)로 시작해 점화→승온→조리→RAP→건조→대기까지 넘김",
}
# run.skip moves a waiting stage to its "condition met" successor; the *_COMPLETE states then
# move on by themselves within ~3 s. Main stage expected after each skip, from the skipped one:
SKIP_NEXT = {2: 3, 3: 4, 4: 6, 6: 7, 7: 1}   # FIRE->HEAT, HEAT->COOK, COOK->RAP, RAP->DRY, DRY->IDLE
HOLD_S = 2.0          # an ON output must still be ON after this (algorithm did not switch it back)
STEP_TIMEOUT_S = 4.0  # out stream is 1 Hz


class AutoTest(QtCore.QObject):
    log = QtCore.Signal(str)
    finished = QtCore.Signal()      # a test generator ended (normally)

    def __init__(self, send_cmd: Callable[[str], None], send_req: Callable[[str, dict], None],
                 parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._send_cmd = send_cmd
        self._send_req = send_req
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._gen: Generator | None = None
        self._wait: tuple[Callable[[], bool], float, str] | None = None
        self._sleep_until = 0.0
        self._results: list[tuple[str, bool, str]] = []
        self._queue: list[str] = []
        # latest data from the board
        self.out: dict[str, Any] = {}
        self.out_n = 0
        self.in_n = 0
        self.rsp: dict[str, dict] = {}
        self.text: list[str] = []
        self.board_ts: int | None = None     # board millis() of the last message (uptime)

    def on_board_ts(self, ts: Any) -> None:
        if isinstance(ts, int) and not isinstance(ts, bool):
            self.board_ts = ts

    # ------------------------------------------------------------------ feeds (MainWindow.handle_line)
    def on_out(self, v: dict[str, Any]) -> None:
        self.out = v
        self.out_n += 1

    def on_in(self, v: dict[str, Any]) -> None:
        self.in_n += 1

    def on_rsp(self, t: str, d: dict[str, Any]) -> None:
        self.rsp[t] = d

    def on_text(self, line: str) -> None:
        self.text.append(line)
        del self.text[:-200]

    # ------------------------------------------------------------------ control
    @property
    def running(self) -> bool:
        return self._gen is not None or bool(self._queue)

    def command(self, args: list[str]) -> None:
        """'/test ...' from the console."""
        if not args:
            self._help()
            return
        if args[0] == "stop":
            self._stop("사용자 중지")
            return
        names = TESTS if args == ["all"] else args
        bad = [n for n in names if n not in TESTS]
        if bad:
            self.log.emit(f"[TEST] 알 수 없는 테스트: {', '.join(bad)}  (/test 로 목록 확인)")
            return
        if self.running:
            self.log.emit("[TEST] 이미 실행 중입니다. /test stop 으로 중지할 수 있습니다.")
            return
        self._results = []
        self._queue = list(names)
        self.log.emit(f"[TEST] 시작: {' '.join(names)}")
        self._next_test()
        self._timer.start()

    def start(self, label: str, gen: Generator) -> bool:
        """Run one generator test from the UI (e.g. a test page). False when busy."""
        if self.running:
            self.log.emit("[TEST] 이미 실행 중입니다. 끝난 뒤 다시 누르거나 중지하세요.")
            return False
        self._results = []
        self._queue = []
        self.log.emit(f"[TEST] 시작: {label}")
        self._gen = gen
        self._timer.start()
        self._advance(None)
        if self._gen is None and not self._queue:
            self._timer.stop()
        return True

    def stop(self) -> None:
        self._stop("사용자 중지")

    def _help(self) -> None:
        self.log.emit("[TEST] 사용법: /test all | /test <이름> [<이름> ...] | /test stop")
        for n in TESTS:
            self.log.emit(f"[TEST]   {n:7s} {DESCRIPTIONS[n]}")

    def _stop(self, why: str) -> None:
        if not self.running:
            self.log.emit("[TEST] 실행 중인 테스트가 없습니다.")
            return
        self._queue = []
        self._gen = None
        self._wait = None
        self._timer.stop()
        self.log.emit(f"[TEST] 중지: {why}")
        self._summary()

    def _next_test(self) -> None:
        while self._queue:
            name = self._queue.pop(0)
            self.log.emit(f"[TEST] ── {name}: {DESCRIPTIONS[name]}")
            self._gen = getattr(self, f"_t_{name}")()
            self._advance(None)
            if self._gen is not None:
                return
        self._gen = None
        self._timer.stop()
        self._summary()

    def _summary(self) -> None:
        ok = sum(1 for _, p, _ in self._results if p)
        fail = [(n, d) for n, p, d in self._results if not p]
        self.log.emit(f"[TEST] 결과: {ok} PASS / {len(fail)} FAIL (총 {len(self._results)})")
        for n, d in fail:
            self.log.emit(f"[TEST]   FAIL {n}" + (f" — {d}" if d else ""))

    # ------------------------------------------------------------------ engine
    def _advance(self, value: Any) -> None:
        try:
            step = self._gen.send(value) if self._gen else None
        except StopIteration:
            self._gen = None
            self._next_test()
            self.finished.emit()
            return
        except Exception as exc:          # a broken test must not take the monitor down
            self._check("내부 오류", False, repr(exc))
            self._gen = None
            self._next_test()
            self.finished.emit()
            return
        if step is None:
            return
        kind = step[0]
        if kind == "until":
            _, pred, timeout, label = step
            self._wait = (pred, time.monotonic() + timeout, label)
        elif kind == "sleep":
            self._sleep_until = time.monotonic() + step[1]
            self._wait = (lambda: time.monotonic() >= self._sleep_until, self._sleep_until + 1, "sleep")

    def _tick(self) -> None:
        if self._wait is None:
            return
        pred, deadline, _ = self._wait
        try:
            done = bool(pred())
        except Exception:
            done = False
        if done:
            self._wait = None
            self._advance(True)
        elif time.monotonic() > deadline:
            self._wait = None
            self._advance(False)

    def _check(self, name: str, ok: bool, detail: str = "") -> None:
        self._results.append((name, ok, detail))
        self.log.emit(f"[TEST] {'PASS' if ok else 'FAIL'} {name}" + (f" — {detail}" if detail else ""))

    # helpers for tests
    @staticmethod
    def until(pred: Callable[[], bool], timeout: float = STEP_TIMEOUT_S, label: str = "") -> tuple:
        return ("until", pred, timeout, label)

    @staticmethod
    def sleep(s: float) -> tuple:
        return ("sleep", s)

    def _bit(self, key: str, ch: int) -> int | None:
        v = self.out.get(key)
        return int(v[ch]) if isinstance(v, list) and ch < len(v) else None

    def _state(self) -> int | None:
        st = self.out.get("state")
        return st if isinstance(st, int) else None

    def _fresh_out(self) -> Callable[[], bool]:
        n0 = self.out_n
        return lambda: self.out_n > n0

    def _request(self, t: str, d: dict | None = None):
        self.rsp.pop(f"{t}.r", None)
        self._send_req(t, d or {})
        got = yield self.until(lambda: f"{t}.r" in self.rsp, STEP_TIMEOUT_S)
        return self.rsp.get(f"{t}.r") if got else None

    def _need_idle(self):
        got = yield self.until(lambda: self._state() is not None, STEP_TIMEOUT_S)
        if not got:
            self._check("출력 스트림 수신", False, "out 스트림이 없습니다 (연결·펌웨어 확인)")
            return False
        if self._state() != 1000:
            self._check("대기 상태 확인", False, f"보드 상태 {self._state()} (대기 1000에서 실행하세요)")
            return False
        return True

    # ------------------------------------------------------------------ tests
    def _t_proto(self):
        d = yield from self._request("hello")
        if d is None or not d.get("ok"):
            self._check("hello 응답", False, "응답 없음 (JSON 프로토콜 미지원 펌웨어?)")
            return
        level, msg = fw_version.check(d.get("fw"))
        self._check("펌웨어 버전", level in ("ok", "new"), f"fw {d.get('fw')} (build {d.get('build', '?')}) — {level}")
        hw = d.get("hw") or {}
        self.log.emit(f"[TEST]   I/O 모드 {hw.get('mode', '?')}, 장치 {hw.get('devices', {})}")
        self._send_req("stream", {"in": True, "out": True})
        i0, o0 = self.in_n, self.out_n
        got = yield self.until(lambda: self.in_n > i0 + 1 and self.out_n > o0, 5.0)
        self._check("in/out 스트림 수신", got, f"in {self.in_n - i0}건, out {self.out_n - o0}건 (5초)")
        for t in ("cfg.rate.get", "cfg.net.get", "hw.get"):
            r = yield from self._request(t)
            self._check(f"{t} 응답", bool(r and r.get("ok")), "" if r else "응답 없음")

    def _t_recipe(self):
        for idx in range(4):
            n0 = len(self.text)
            self._send_cmd(f"ba+get=20,{idx},0")
            got = yield self.until(lambda: any(f"[RECIPE] index={idx}" in ln for ln in self.text[n0:]), 3.0)
            self._check(f"레시피 {idx} 읽기", got)

    def _t_outputs(self, key: str, code: int, count: int, label: str, hold: bool):
        ok_idle = yield from self._need_idle()
        if not ok_idle:
            return
        # Like the monitor's "출력 수동 제어" checkbox: board manual output hold (IDLE_WAIT).
        r = yield from self._request("manual", {"hold": True, "lease_s": 300})
        if r and r.get("ok"):
            got = yield self.until(lambda: self.out.get("manual_hold") == 1, STEP_TIMEOUT_S)
            self._check("수동 출력 유지 ON", got, f"out.mh={self.out.get('manual_hold')}")
        else:
            self.log.emit(f"[TEST]   수동 출력 유지 없음 ({(r or {}).get('err', '응답 없음')}): 알고리즘이 덮어쓰는 출력은 FAIL")
        try:
            yield from self._outputs_loop(key, code, count, label, hold)
        finally:
            if r and r.get("ok"):
                self._send_req("manual", {"hold": False})

    def _outputs_loop(self, key: str, code: int, count: int, label: str, hold: bool):
        for ch in range(count):
            self._send_cmd(f"ba+set={code},{ch},1")
            on = yield self.until(lambda: self._bit(key, ch) == 1)
            if on and hold:
                yield self.sleep(HOLD_S)
                yield self.until(self._fresh_out(), STEP_TIMEOUT_S)
                kept = self._bit(key, ch) == 1
                self._check(f"{label} CH{ch} ON", kept,
                            "" if kept else f"ON 후 {HOLD_S:.0f}초 안에 다시 꺼짐 (알고리즘이 덮어씀)")
            else:
                self._check(f"{label} CH{ch} ON", on, "" if on else "out 값이 바뀌지 않음")
            self._send_cmd(f"ba+set={code},{ch},0")
            off = yield self.until(lambda: self._bit(key, ch) == 0)
            self._check(f"{label} CH{ch} OFF", off, "" if off else "out 값이 바뀌지 않음")

    def _t_gpo(self):
        yield from self._t_outputs("gpo", 8, 2, "GPO", hold=False)

    def _t_fet(self):
        yield from self._t_outputs("fet", 9, 8, "FET", hold=True)

    def _t_relay(self):
        yield from self._t_outputs("relay", 7, 8, "RELAY", hold=True)

    def _t_run(self):
        ok_idle = yield from self._need_idle()
        if not ok_idle:
            return
        self._send_cmd("ba+run=1,0,0")
        started = yield self.until(lambda: (self._state() or 0) // 1000 in (2, 3, 4), 6.0)
        self._check("운전 시작 (레시피 0)", started, f"상태 {self._state()}")
        if started:
            yield self.sleep(3.0)
            st = self._state()
            self._check("운전 유지", st is not None and st // 1000 in (2, 3, 4), f"상태 {st}")
        self._send_cmd("ba+run=7,0,0")
        back = yield self.until(lambda: self._state() == 1000, 40.0)
        self._check("정지 → 대기 복귀", back, f"상태 {self._state()}")
        if back:
            rl, fe = self.out.get("relay") or [], self.out.get("fet") or []
            clear = not any(rl) and not any(fe)
            self._check("정지 후 릴레이·FET OFF", clear, f"relay {rl} fet {fe}")

    def _t_heat(self):
        ok_idle = yield from self._need_idle()
        if not ok_idle:
            return
        self._send_cmd("ba+run=1,0,0")            # recipe 0: smoke off -> HEAT_RAMP_UP
        started = yield self.until(lambda: (self._state() or 0) // 1000 == 3, 6.0)
        self._check("승온 시작 (레시피 0)", started, f"상태 {self._state()}")
        if started:
            yield self.sleep(5.0)
            yield self.until(self._fresh_out(), STEP_TIMEOUT_S)
            st = self._state()
            self._check("승온 유지 (상온에서 바로 조리로 넘어가지 않음)", st is not None and st // 1000 == 3,
                        f"상태 {st}")
            h1, h2 = self._bit("relay", 0), self._bit("relay", 1)
            self._check("히터 1·2 함께 ON", h1 == 1 and h2 == 1, f"HEATER1={h1} HEATER2={h2}")
        self._send_cmd("ba+run=7,0,0")
        back = yield self.until(lambda: self._state() == 1000, 40.0)
        self._check("정지 → 대기 복귀", back, f"상태 {self._state()}")

    def _t_skip(self):
        ok_idle = yield from self._need_idle()
        if not ok_idle:
            return
        self._send_cmd("ba+run=1,2,0")            # recipe 2: smoke on -> starts at FIRE
        started = yield self.until(lambda: (self._state() or 0) // 1000 == 2, 6.0)
        self._check("운전 시작 (레시피 2, 점화)", started, f"상태 {self._state()}")
        if not started:
            return
        names = {2: "점화", 3: "승온", 4: "조리", 6: "RAP", 7: "건조", 1: "대기"}
        for _ in range(5):
            main = (self._state() or 0) // 1000
            want = SKIP_NEXT.get(main)
            if want is None:
                break
            d = yield from self._request("run.skip")
            if d is None or not d.get("ok"):
                err = (d or {}).get("err", "응답 없음")
                hint = " (보드 펌웨어에 run.skip 없음)" if err == "UNKNOWN_TYPE" else ""
                self._check(f"단계 넘기기 {names.get(main, main)}", False, f"{err}{hint}")
                break                            # still stop the run below
            got = yield self.until(lambda: (self._state() or 0) // 1000 == want, 8.0)
            self._check(f"단계 넘기기 {names.get(main, main)} → {names.get(want, want)}", got,
                        f"{d.get('from')} → {d.get('to')}, 현재 상태 {self._state()}")
            if not got:
                break
        if self._state() != 1000:
            self._send_cmd("ba+run=7,0,0")       # leave the board idle
            yield self.until(lambda: self._state() == 1000, 40.0)
        self._check("종료 후 대기", self._state() == 1000, f"상태 {self._state()}")
