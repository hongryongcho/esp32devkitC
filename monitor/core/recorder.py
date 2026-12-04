"""SQLite recorder: legacy status, "in" stream, "out" stream, text/command lines.

One file per connection: monitor/logs/YYYY-MM/DD/YYYYMMDD_HHMMSS_<port>.sqlite (core/log_store.py)
Raw JSON is stored as-is so later firmware fields are never lost.
"""
from __future__ import annotations

import csv
import datetime
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from .log_store import day_dir
from .protocol import flatten

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS status(
    pc_ts REAL NOT NULL,
    state INTEGER,
    name  TEXT,
    raw   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stream_in(
    pc_ts  REAL NOT NULL,
    seq    INTEGER,
    dev_ts INTEGER,
    raw    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stream_out(
    pc_ts  REAL NOT NULL,
    seq    INTEGER,
    dev_ts INTEGER,
    state  INTEGER,
    raw    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS textlog(
    pc_ts REAL NOT NULL,
    dir   TEXT NOT NULL,   -- 'rx' | 'tx'
    line  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_status_ts ON status(pc_ts);
CREATE INDEX IF NOT EXISTS idx_in_ts ON stream_in(pc_ts);
CREATE INDEX IF NOT EXISTS idx_out_ts ON stream_out(pc_ts);
CREATE INDEX IF NOT EXISTS idx_text_ts ON textlog(pc_ts);
"""


class Recorder:
    def __init__(self, path: Path, port: str, baud: int) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.executescript(SCHEMA)
        self._db.executemany(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
            [("started", time.strftime("%Y-%m-%d %H:%M:%S")),
             ("port", port), ("baud", str(baud)), ("format", "v2-status+proto1")],
        )
        self._db.commit()
        self._dirty = False

    @staticmethod
    def default_path(log_dir: Path, port: str) -> Path:
        safe_port = "".join(c for c in port if c.isalnum())
        now = datetime.datetime.now()
        return day_dir(log_dir, now.date()) / f"{now:%Y%m%d_%H%M%S}_{safe_port}.sqlite"

    def add_status(self, ts: float, raw: str, data: dict[str, Any]) -> None:
        self._db.execute("INSERT INTO status(pc_ts, state, name, raw) VALUES (?, ?, ?, ?)",
                         (ts, data.get("state"), data.get("name"), raw))
        self._dirty = True

    def add_in(self, ts: float, raw: str, msg: dict[str, Any]) -> None:
        self._db.execute("INSERT INTO stream_in(pc_ts, seq, dev_ts, raw) VALUES (?, ?, ?, ?)",
                         (ts, msg.get("s"), msg.get("ts"), raw))
        self._dirty = True

    def add_out(self, ts: float, raw: str, msg: dict[str, Any]) -> None:
        d = msg.get("d") if isinstance(msg.get("d"), dict) else {}
        self._db.execute("INSERT INTO stream_out(pc_ts, seq, dev_ts, state, raw) VALUES (?, ?, ?, ?, ?)",
                         (ts, msg.get("s"), msg.get("ts"), d.get("st"), raw))
        self._dirty = True

    def add_text(self, ts: float, direction: str, line: str) -> None:
        self._db.execute("INSERT INTO textlog(pc_ts, dir, line) VALUES (?, ?, ?)",
                         (ts, direction, line))
        self._dirty = True

    def flush(self) -> None:
        if self._dirty:
            self._db.commit()
            self._dirty = False

    def close(self) -> None:
        self.flush()
        self._db.close()


# ---------------------------------------------------------------------- reading
def _ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _load_json_rows(path: Path, table: str) -> list[tuple[float, dict[str, Any]]]:
    db = _ro(path)
    try:
        if not _has_table(db, table):
            return []
        rows = db.execute(f"SELECT pc_ts, raw FROM {table} ORDER BY pc_ts").fetchall()
    finally:
        db.close()
    out = []
    for ts, raw in rows:
        try:
            out.append((ts, json.loads(raw)))
        except json.JSONDecodeError:
            continue
    return out


def load_status(path: Path) -> list[tuple[float, dict[str, Any]]]:
    return _load_json_rows(path, "status")


def load_in(path: Path) -> list[tuple[float, dict[str, Any]]]:
    """Returns (pc_ts, whole envelope)."""
    return _load_json_rows(path, "stream_in")


def load_out(path: Path) -> list[tuple[float, dict[str, Any]]]:
    return _load_json_rows(path, "stream_out")


def load_text(path: Path) -> list[tuple[float, str, str]]:
    db = _ro(path)
    try:
        return db.execute("SELECT pc_ts, dir, line FROM textlog ORDER BY pc_ts").fetchall()
    finally:
        db.close()


def export_rows_csv(rows: list[tuple[float, dict[str, Any]]], csv_path: Path) -> int:
    """Write rows to CSV with arrays flattened into columns. Returns row count."""
    flat_rows = []
    columns: list[str] = ["pc_time"]
    seen = set(columns)
    for ts, d in rows:
        flat = {"pc_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
                           + f".{int((ts % 1) * 1000):03d}"}
        flat.update(flatten(d))
        for k in flat:
            if k not in seen:
                seen.add(k)
                columns.append(k)
        flat_rows.append(flat)
    # utf-8-sig so Excel opens Korean text correctly.
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(flat_rows)
    return len(flat_rows)


# Backward-compatible name used by earlier code.
export_status_csv = export_rows_csv
