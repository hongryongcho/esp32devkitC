"""Log folder layout and retention.

Layout:  <log_dir>/YYYY-MM/DD/YYYYMMDD_HHMMSS_<port>.sqlite   (date = when recording started)
Retention: day folders older than KEEP_DAYS are deleted (the file being recorded is never touched).
Files from the old flat layout (<log_dir>/YYYYMMDD_*.sqlite) are moved into their day folder.
"""
from __future__ import annotations

import datetime as dt
import re
import shutil
from pathlib import Path

KEEP_DAYS = 31                      # about one month
_FLAT = re.compile(r"^(\d{4})(\d{2})(\d{2})_\d{6}_.*\.sqlite(-journal)?$")
_MONTH = re.compile(r"^\d{4}-\d{2}$")
_DAY = re.compile(r"^\d{2}$")


def day_dir(log_dir: Path, when: dt.date) -> Path:
    return Path(log_dir) / f"{when:%Y-%m}" / f"{when:%d}"


def organize(log_dir: Path) -> int:
    """Move flat-layout files into YYYY-MM/DD. Returns the number of files moved."""
    log_dir = Path(log_dir)
    if not log_dir.is_dir():
        return 0
    moved = 0
    for f in log_dir.iterdir():
        m = _FLAT.match(f.name)
        if not f.is_file() or not m:
            continue
        try:
            dest = day_dir(log_dir, dt.date(int(m[1]), int(m[2]), int(m[3])))
            dest.mkdir(parents=True, exist_ok=True)
            if not (dest / f.name).exists():
                shutil.move(str(f), str(dest / f.name))
                moved += 1
        except (ValueError, OSError):
            continue                    # bad date in the name / file in use: leave it where it is
    return moved


def prune(log_dir: Path, keep_days: int = KEEP_DAYS, active: Path | None = None,
          today: dt.date | None = None) -> list[Path]:
    """Delete day folders dated before today - keep_days. Returns the deleted files."""
    log_dir = Path(log_dir)
    if not log_dir.is_dir():
        return []
    cutoff = (today or dt.date.today()) - dt.timedelta(days=keep_days)
    active_names = set()
    if active is not None:
        active_names = {Path(active).resolve(), Path(str(active) + "-journal").resolve()}
    removed: list[Path] = []
    for month in sorted(p for p in log_dir.iterdir() if p.is_dir() and _MONTH.match(p.name)):
        for day in sorted(p for p in month.iterdir() if p.is_dir() and _DAY.match(p.name)):
            try:
                date = dt.date(int(month.name[:4]), int(month.name[5:]), int(day.name))
            except ValueError:
                continue
            if date >= cutoff:
                continue
            for f in day.iterdir():
                if f.is_file() and f.resolve() not in active_names:
                    try:
                        f.unlink()
                        removed.append(f)
                    except OSError:
                        pass            # open in another program: try again next time
            _rmdir_if_empty(day)
        _rmdir_if_empty(month)
    return removed


def _rmdir_if_empty(p: Path) -> None:
    try:
        p.rmdir()                       # only succeeds when empty
    except OSError:
        pass
