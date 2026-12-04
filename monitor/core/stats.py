"""Per-stream receive statistics: rate (Hz), sequence gaps, age."""
from __future__ import annotations

from collections import deque


class StreamStats:
    WINDOW_SEC = 5.0

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.count = 0
        self.lost = 0
        self.last_ts = 0.0
        self._last_seq: int | None = None
        self._times: deque[float] = deque()

    def update(self, ts: float, seq: int | None = None) -> None:
        self.count += 1
        self.last_ts = ts
        self._times.append(ts)
        if seq is not None:
            if self._last_seq is not None:
                gap = seq - self._last_seq - 1
                if gap > 0:
                    self.lost += gap
                # gap < 0: board rebooted and the sequence restarted; just resync.
            self._last_seq = seq

    def rate(self, now: float) -> float:
        while self._times and now - self._times[0] > self.WINDOW_SEC:
            self._times.popleft()
        if len(self._times) < 2:
            return 0.0
        span = self._times[-1] - self._times[0]
        return (len(self._times) - 1) / span if span > 0 else 0.0

    def age(self, now: float) -> float | None:
        return None if self.last_ts == 0.0 else now - self.last_ts
