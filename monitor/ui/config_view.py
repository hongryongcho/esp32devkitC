"""Config tab: edit the per-recipe algorithm parameters and write them to the board.

Writes use ba+set=<field_id>,<recipe>,<value> one field at a time (UART_COMMAND_PROTOCOL.md §3.2),
in an order that keeps the profile valid after every write, then read the recipe back
(ba+get=20) to confirm what the board actually stored.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from core import recipe as rc
from ui import theme
from ui.recipe_store import RecipeStore

PAIR_RULES = [(27, 28), (32, 33), (42, 43), (48, 49)]      # (lo, hi): lo < hi
READ_TIMEOUT_S = 3.0
READ_TRIES = 3


class FieldEditor(QtWidgets.QWidget):
    """One parameter row: editor + board value hint."""
    edited = QtCore.Signal(int, int)       # fid, value

    def __init__(self, f: rc.Field) -> None:
        super().__init__()
        self.f = f
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if f.choices:
            self.w: QtWidgets.QWidget = QtWidgets.QComboBox()
            for i, c in enumerate(f.choices):
                self.w.addItem(f"{i}: {c}" if c not in ("0", "1") else c, i)
            self.w.currentIndexChanged.connect(lambda _: self.edited.emit(f.fid, self.value()))
        else:
            self.w = QtWidgets.QSpinBox()
            self.w.setRange(f.lo, f.hi)
            self.w.setAlignment(QtCore.Qt.AlignRight)
            if f.unit:
                self.w.setSuffix(f" {f.unit}")
            self.w.setKeyboardTracking(False)
            self.w.valueChanged.connect(lambda v: self.edited.emit(f.fid, int(v)))
        self.w.setMinimumWidth(120)
        if f.tip:
            self.w.setToolTip(f.tip)
        self.hint = theme.label("", "muted")
        self.hint.setMinimumWidth(70)
        lay.addWidget(self.w)
        lay.addWidget(self.hint)

    def value(self) -> int:
        if isinstance(self.w, QtWidgets.QComboBox):
            return int(self.w.currentData())
        return int(self.w.value())

    def set_value(self, v: int) -> None:
        self.w.blockSignals(True)
        if isinstance(self.w, QtWidgets.QComboBox):
            i = self.w.findData(v)
            self.w.setCurrentIndex(i if i >= 0 else 0)
        else:
            self.w.setValue(v)
        self.w.blockSignals(False)

    def set_marks(self, board: int | None, invalid: bool) -> None:
        modified = board is not None and board != self.value()
        if bool(self.w.property("modified")) != modified or bool(self.w.property("invalid")) != invalid:
            self.w.setProperty("modified", modified)
            self.w.setProperty("invalid", invalid)
            theme.repolish(self.w)
        if board is None:
            self.hint.setText("")
        elif modified:
            shown = self.f.choices[board] if self.f.choices and 0 <= board < len(self.f.choices) else board
            self.hint.setText(f"보드: {shown}")
        else:
            self.hint.setText("")


class RecipePage(QtWidgets.QWidget):
    commands = QtCore.Signal(list)        # lines to send, paced

    def __init__(self, store: RecipeStore) -> None:
        super().__init__()
        self._store = store
        self._drafts: dict[int, rc.Values] = {}
        self._verify: dict[int, rc.Values] = {}
        self._prev_board: dict[int, rc.Values] = {}
        self._cur = 0
        self._connected = False

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # ---- header -------------------------------------------------------
        head = theme.card()
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(16, 12, 16, 12)
        title = QtWidgets.QVBoxLayout()
        title.addWidget(theme.label("레시피 파라미터", "h1"))
        title.addWidget(theme.label("레시피를 고르면 해당 레시피의 알고리즘 변수를 편집할 수 있습니다. "
                                    "변경 항목은 주황색으로 표시됩니다.", "muted"))
        hl.addLayout(title, 1)
        hl.addWidget(theme.label("레시피", "muted"))
        self._combo = QtWidgets.QComboBox()
        self._combo.setMinimumWidth(190)
        for i, n in enumerate(rc.RECIPE_NAMES):
            self._combo.addItem(f"{i}  ·  {n}", i)
        self._combo.currentIndexChanged.connect(self._on_recipe_changed)
        hl.addWidget(self._combo)
        self._b_read = QtWidgets.QPushButton("보드에서 읽기")
        self._b_read.clicked.connect(lambda: self.read([self._cur]))
        self._b_read_all = QtWidgets.QPushButton("전체 읽기")
        self._b_read_all.clicked.connect(self.read_all)
        b_def = QtWidgets.QPushButton("기본값")
        b_def.setToolTip("펌웨어 기본값 (ConfigManager::setDefaultRecipeProfile)")
        m = QtWidgets.QMenu(b_def)
        m.addAction("현재 레시피에 기본값 불러오기", self._load_defaults)
        m.addAction("모든 레시피에 기본값 불러오기", lambda: self._load_defaults(all_recipes=True))
        m.addSeparator()
        self._act_def_all = m.addAction("모든 레시피를 기본값으로 보드에 저장…", self._save_defaults_all)
        b_def.setMenu(m)
        hl.addWidget(self._b_read)
        hl.addWidget(self._b_read_all)
        hl.addWidget(b_def)
        root.addWidget(head)

        # ---- stage cards --------------------------------------------------
        self._editors: dict[int, FieldEditor] = {}
        body = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        for stage, name, eng in rc.STAGES:
            box = QtWidgets.QGroupBox(f"{stage + 1}.  {name}   ·   {eng}")
            form = QtWidgets.QGridLayout(box)
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(6)
            fields = [f for f in rc.FIELDS if f.stage == stage]
            half = (len(fields) + 1) // 2
            for n, f in enumerate(fields):
                ed = FieldEditor(f)
                ed.edited.connect(self._on_edited)
                self._editors[f.fid] = ed
                r, c = (n, 0) if n < half else (n - half, 2)
                lab = QtWidgets.QLabel(f.label)
                lab.setToolTip(f"field id {f.fid}  ·  key '{f.key}'" + (f"\n{f.tip}" if f.tip else ""))
                form.addWidget(lab, r, c)
                form.addWidget(ed, r, c + 1)
            form.setColumnStretch(1, 1)
            form.setColumnStretch(3, 1)
            form.setRowStretch(half, 1)
            grid.addWidget(box, stage // 2, stage % 2)
        grid.setRowStretch(2, 1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # ---- footer -------------------------------------------------------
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
        self._b_revert.clicked.connect(self._revert)
        self._b_select = QtWidgets.QPushButton("활성 레시피로 지정")
        self._b_select.setToolTip("ba+set=20,<recipe>,0  — 운전 시작 없이 활성 레시피만 변경")
        self._b_select.clicked.connect(self._select_active)
        self._b_apply = QtWidgets.QPushButton("보드에 적용")
        self._b_apply.setObjectName("primary")
        self._b_apply.clicked.connect(self._apply)
        for b in (b_load, b_save, self._b_revert, self._b_select, self._b_apply):
            fl.addWidget(b)
        root.addWidget(foot)

        store.changed.connect(self._on_board)
        self._reads: dict[int, tuple[float, int]] = {}     # recipe -> (deadline, tries)
        self._read_failed: set[int] = set()
        self._read_timer = QtCore.QTimer(self)
        self._read_timer.timeout.connect(self._check_reads)
        self._read_timer.start(500)
        self._load_editors()

    # ------------------------------------------------------------------ public
    def set_connected(self, on: bool) -> None:
        self._connected = on
        if not on:
            self._reads.clear()
        self._refresh()

    def read_all(self) -> None:
        self.read(list(range(len(rc.RECIPE_NAMES))))

    def read(self, idxs: list[int], retry: bool = False) -> None:
        """Request recipes and re-request any that do not arrive (board busy/booting)."""
        if not self._connected:
            return
        now = time.time()
        for n, i in enumerate(idxs):
            tries = self._reads.get(i, (0.0, 0))[1] + 1 if retry else 1
            self._reads[i] = (now + READ_TIMEOUT_S + n * 0.2, tries)
            self._read_failed.discard(i)
        self.commands.emit([rc.cmd_read(i) for i in idxs])
        self._refresh()

    def _check_reads(self) -> None:
        now = time.time()
        late = [i for i, (dl, _) in self._reads.items() if now > dl]
        if not late:
            return
        again = [i for i in late if self._reads[i][1] < READ_TRIES]
        for i in late:
            if i not in again:
                self._reads.pop(i)
                self._read_failed.add(i)
        if again:
            self.read(again, retry=True)
        else:
            self._refresh()

    def select_recipe(self, idx: int) -> None:
        i = self._combo.findData(idx)
        if i >= 0:
            self._combo.setCurrentIndex(i)

    # ------------------------------------------------------------------ state
    def _draft(self) -> rc.Values:
        return self._drafts.setdefault(self._cur, dict(self._store.board.get(self._cur, {})))

    def _load_editors(self) -> None:
        d = self._draft()
        for fid, ed in self._editors.items():
            ed.set_value(d.get(fid, ed.f.lo))
        self._refresh()

    def _on_recipe_changed(self) -> None:
        self._cur = int(self._combo.currentData())
        self._load_editors()

    def _on_edited(self, fid: int, value: int) -> None:
        self._draft()[fid] = value
        self._refresh()

    def _on_board(self, idx: int) -> None:
        new = self._store.board[idx]
        old_draft = self._drafts.get(idx)
        prev_board = self._prev_board.get(idx, {})
        if not old_draft:
            self._drafts[idx] = dict(new)
        else:
            # keep user edits, follow the board for untouched fields
            for fid, v in new.items():
                if fid not in old_draft or old_draft.get(fid) == prev_board.get(fid, v):
                    old_draft[fid] = v
        self._prev_board[idx] = dict(new)
        self._reads.pop(idx, None)
        self._read_failed.discard(idx)
        want = self._verify.pop(idx, None)
        if want is not None:
            bad = [rc.FIELD_BY_ID[f] for f, v in want.items() if new.get(f) != v]
            if bad:
                names = ", ".join(f"{rc.STAGES[f.stage][1]}·{f.label}" for f in bad)
                self._set_msg(f"보드가 일부 값을 거부했습니다: {names}", theme.ERR)
            else:
                self._set_msg(f"{rc.recipe_name(idx)} 적용 완료 — 보드 값 확인됨", theme.OK)
        if idx == self._cur:
            self._load_editors()

    def _changes(self) -> list[int]:
        """Fields to write. Board unknown: every field (a complete draft is written blind)."""
        d = self._draft()
        board = self._store.board.get(self._cur)
        if not board:
            return list(rc.FIELD_BY_ID) if len(d) == len(rc.FIELDS) else []
        return [fid for fid in rc.FIELD_BY_ID if fid in d and d.get(fid) != board.get(fid)]

    def _refresh(self) -> None:
        d = self._draft()
        board = self._store.board.get(self._cur)
        invalid: set[int] = set()
        for lo, hi in PAIR_RULES:
            if d.get(lo, 0) >= d.get(hi, 0) and lo in d:
                invalid |= {lo, hi}
        for fid, ed in self._editors.items():
            ed.set_marks(board.get(fid) if board else None, fid in invalid)
        n = len(self._changes())
        errs = rc.validate(d) if d else []
        self._b_apply.setText(f"보드에 적용 ({n})" if n else "보드에 적용")
        self._b_apply.setEnabled(self._connected and n > 0 and not errs)
        self._b_revert.setEnabled(bool(board) and n > 0)
        self._b_read.setEnabled(self._connected)
        self._b_read_all.setEnabled(self._connected)
        self._b_select.setEnabled(self._connected)
        self._act_def_all.setEnabled(self._connected)
        if errs:
            self._set_msg("  ·  ".join(errs), theme.ERR)
        elif self._msg.property("sticky") is True:
            pass
        elif not board:
            if not self._connected:
                text = "연결 안 됨 — 연결하면 보드에서 자동으로 읽습니다."
            elif self._cur in self._reads:
                text = f"보드에서 읽는 중… (시도 {self._reads[self._cur][1]}/{READ_TRIES})"
            elif self._cur in self._read_failed:
                text = "보드 응답 없음 — '보드에서 읽기'로 다시 시도하거나, '기본값'으로 채운 뒤 보드에 적용하세요."
            else:
                text = "보드 값을 아직 읽지 않았습니다."
            if n:
                text += f"  (입력값 {n}개 전체를 보드에 기록할 수 있습니다)"
            self._set_msg(text, theme.WARN)
        elif n:
            self._set_msg(f"변경 {n}개 — '보드에 적용'을 누르면 보드에 저장(NVS)됩니다.", theme.WARN)
        else:
            t = time.strftime("%H:%M:%S", time.localtime(self._store.read_ts.get(self._cur, time.time())))
            active = "  ·  활성 레시피" if self._store.active == self._cur else ""
            self._set_msg(f"보드 값과 동일 (읽은 시각 {t}){active}", theme.MUTED)
        self._msg.setProperty("sticky", False)

    def _set_msg(self, text: str, color: str) -> None:
        self._msg.setText(text)
        self._msg.setStyleSheet(f"color:{color};")
        self._msg.setProperty("sticky", color in (theme.OK, theme.ERR, theme.ACCENT))

    # ------------------------------------------------------------------ actions
    def _revert(self) -> None:
        self._drafts[self._cur] = dict(self._store.board.get(self._cur, {}))
        self._load_editors()

    def _select_active(self) -> None:
        self.commands.emit([rc.cmd_select(self._cur)])
        self._store.set_active(self._cur)
        self._set_msg(f"활성 레시피 → {rc.recipe_name(self._cur)}", theme.OK)
        self._refresh()

    def _load_defaults(self, all_recipes: bool = False) -> None:
        for i in (range(len(rc.RECIPE_NAMES)) if all_recipes else [self._cur]):
            self._drafts[i] = dict(rc.DEFAULTS)
        self._load_editors()
        who = "모든 레시피" if all_recipes else rc.recipe_name(self._cur)
        self._set_msg(f"{who}에 펌웨어 기본값을 불러왔습니다 — '보드에 적용'으로 저장하세요.", theme.ACCENT)
        self._refresh()

    def _write_lines(self, idx: int, target: rc.Values) -> tuple[list[str], list[tuple[int, int]]] | None:
        """Ordered ba+set lines that bring recipe idx to `target` (complete values)."""
        board = self._store.board.get(idx)
        order = rc.order_changes(board, target) if board else rc.blind_order(target)
        if order is None:
            return None
        return [rc.cmd_set_field(fid, idx, v) for fid, v in order], order

    def _send_writes(self, jobs: list[tuple[int, rc.Values, list[str]]]) -> None:
        lines: list[str] = []
        for idx, target, writes in jobs:
            self._verify[idx] = dict(target)
            lines += writes
        self.commands.emit(lines)
        # read back after the queued writes have gone out (TX is paced in MainWindow)
        QtCore.QTimer.singleShot(int(len(lines) * 130) + 300, lambda: self.read([i for i, _, _ in jobs]))
        self._set_msg(f"적용 중… 명령 {len(lines)}개 (완료 후 보드 값을 다시 읽어 확인합니다)", theme.ACCENT)

    def _apply(self) -> None:
        board = self._store.board.get(self._cur)
        d = self._draft()
        target = {**board, **{fid: d[fid] for fid in self._changes()}} if board else dict(d)
        if rc.validate(target) or len(target) != len(rc.FIELDS):
            return
        got = self._write_lines(self._cur, target)
        if got is None:
            self._set_msg("유효한 적용 순서를 찾지 못했습니다. 값을 확인하세요.", theme.ERR)
            return
        writes, order = got
        if board:
            lines = []
            for fid, v in order:
                f = rc.FIELD_BY_ID[fid]
                lines.append(f"  {rc.STAGES[f.stage][1]} · {f.label}:  {board.get(fid)} → {v} {f.unit}")
            text = f"{rc.recipe_name(self._cur)} 레시피에 {len(order)}개 값을 적용할까요?\n\n" + "\n".join(lines)
        else:
            text = (f"보드 값을 읽지 못한 상태입니다.\n{rc.recipe_name(self._cur)} 레시피의 32개 값 전체를 "
                    f"현재 입력값으로 기록할까요? (명령 {len(writes)}개)")
        if QtWidgets.QMessageBox.question(self, "보드에 적용", text) != QtWidgets.QMessageBox.Yes:
            return
        self._send_writes([(self._cur, target, writes)])

    def _save_defaults_all(self) -> None:
        n = len(rc.RECIPE_NAMES)
        ans = QtWidgets.QMessageBox.question(
            self, "기본값 저장", f"레시피 {n}개 모두를 펌웨어 기본값으로 보드에 저장할까요?\n기존 레시피 값은 덮어써집니다.")
        if ans != QtWidgets.QMessageBox.Yes:
            return
        jobs = []
        for i in range(n):
            self._drafts[i] = dict(rc.DEFAULTS)
            got = self._write_lines(i, rc.DEFAULTS)
            if got:
                jobs.append((i, dict(rc.DEFAULTS), got[0]))
        self._load_editors()
        self._send_writes(jobs)

    def _save_file(self) -> None:
        name = rc.recipe_name(self._cur).replace(" ", "_")
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "레시피 저장", f"recipe_{self._cur}_{name}.json",
                                                        "JSON (*.json)")
        if not path:
            return
        obj = {"recipe_no": self._cur, "name": rc.recipe_name(self._cur), "stages": rc.to_stage_dicts(self._draft())}
        Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
        self._set_msg(f"저장됨: {path}", theme.OK)

    def _load_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "레시피 불러오기", "", "JSON (*.json)")
        if not path:
            return
        try:
            parsed = rc.from_recipe_json(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            self._set_msg(f"불러오기 실패: {exc}", theme.ERR)
            return
        if parsed is None:
            self._set_msg("레시피 JSON 형식이 아닙니다 (recipe_no, stages 필요)", theme.ERR)
            return
        _, vals = parsed
        self._draft().update(vals)        # loaded into the recipe currently selected
        self._load_editors()


class ConfigView(QtWidgets.QWidget):
    """Left navigation + pages (recipe parameters, communication)."""

    def __init__(self, store: RecipeStore, net_page: QtWidgets.QWidget, stream_page: QtWidgets.QWidget,
                 hw_page: QtWidgets.QWidget,
                 extra_pages: list[tuple[str, QtWidgets.QWidget]] | None = None) -> None:
        super().__init__()
        self.recipe = RecipePage(store)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(14)
        nav = QtWidgets.QListWidget()
        nav.setObjectName("nav")
        nav.setFixedWidth(220)
        stack = QtWidgets.QStackedWidget()
        pages = [("레시피 파라미터", self.recipe), ("WiFi / MQTT", net_page), ("I/O 보드", hw_page)]
        pages += list(extra_pages or [])
        pages.append(("통신 / 스트림", stream_page))
        for title, page in pages:
            nav.addItem(title)
            stack.addWidget(page)
        nav.currentRowChanged.connect(stack.setCurrentIndex)
        nav.setCurrentRow(0)
        lay.addWidget(nav)
        lay.addWidget(stack, 1)
