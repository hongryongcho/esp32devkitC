"""Board-side recipe values shared by the Config and Operation tabs."""
from __future__ import annotations

import time

from PySide6 import QtCore

from core.recipe import Values


class RecipeStore(QtCore.QObject):
    changed = QtCore.Signal(int)          # recipe index whose board values arrived
    active_changed = QtCore.Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.board: dict[int, Values] = {}
        self.read_ts: dict[int, float] = {}
        self.active: int | None = None

    def set_board(self, idx: int, vals: Values) -> None:
        self.board[idx] = dict(vals)
        self.read_ts[idx] = time.time()
        self.changed.emit(idx)

    def set_active(self, idx: int) -> None:
        if idx != self.active:
            self.active = idx
            self.active_changed.emit(idx)

    def get(self, idx: int | None) -> Values | None:
        return self.board.get(idx) if idx is not None else None
