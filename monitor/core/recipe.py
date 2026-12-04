"""Recipe parameters used by the firmware algorithm.

Field ids, stage grouping and validation follow src/ConfigManager.h (RecipeFieldId)
and ConfigManager::validateRecipeProfile. Command formats follow
UART_COMMAND_PROTOCOL.md §3.2 / §3.3 / §3.7. Keep this file in sync with both.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# UART_RECIPE_JSON_PROTOCOL.md "Recipe Index Mapping"
RECIPE_NAMES = ["Brisket", "Spare Ribs", "Pulled Pork", "Chicken"]

# stage_no -> title
STAGES = [
    (0, "점화", "Smoke Ignition"),
    (1, "조리", "Cooking"),
    (2, "건조", "Drying"),
    (3, "보온", "Holding"),
]

FUEL_TYPES = ["Pellet", "Charcoal", "Woodchip", "Hybrid"]


@dataclass(frozen=True)
class Field:
    fid: int            # ba+set field id (21~52)
    stage: int          # 0..3
    key: str            # JSON key inside the stage (ba+recipe)
    label: str
    unit: str = ""
    lo: int = 0
    hi: int = 65535
    choices: tuple[str, ...] = ()     # enum / on-off fields
    tip: str = ""


TEMP_HI = 600
SEC_HI = 3600
MIN_HI = 6000

FIELDS: list[Field] = [
    # stage 0: ignition
    Field(21, 0, "fuel_type", "연료 종류", choices=tuple(FUEL_TYPES)),
    Field(22, 0, "smoke_enable", "스모크(점화) 사용", choices=("OFF", "ON"),
          tip="ON: 시작 시 점화 단계부터, OFF: 바로 승온 단계부터"),
    Field(23, 0, "ignite_t1", "점화 온도 T1", "°C", 0, TEMP_HI, tip="점화기 근접 TC 기준"),
    Field(24, 0, "ignite_t2", "점화 온도 T2", "°C", 0, TEMP_HI, tip="점화기 원거리 TC 기준"),
    Field(25, 0, "pump_condition", "펌프 조건", choices=("0", "1")),
    Field(26, 0, "pump_power", "펌프 출력", "%", 0, 100),
    Field(27, 0, "reignite_t1", "재점화 T1", "°C", 0, TEMP_HI, tip="재점화 T1 < T2"),
    Field(28, 0, "reignite_t2", "재점화 T2", "°C", 0, TEMP_HI),
    Field(29, 0, "pump_on_sec", "펌프 ON", "s", 0, SEC_HI),
    Field(30, 0, "pump_off_sec", "펌프 OFF", "s", 0, SEC_HI),
    # stage 1: cooking
    Field(31, 1, "cook_minutes", "조리 시간", "분", 0, MIN_HI),
    Field(32, 1, "oven_min", "오븐 하한", "°C", 0, TEMP_HI, tip="승온 단계 목표 온도이기도 함"),
    Field(33, 1, "oven_max", "오븐 상한", "°C", 0, TEMP_HI),
    Field(34, 1, "oven_error_pct", "온도 허용 오차", "%", 0, 100),
    Field(35, 1, "heater_on_sec", "히터 ON", "s", 0, SEC_HI),
    Field(36, 1, "heater_off_sec", "히터 OFF", "s", 0, SEC_HI),
    Field(37, 1, "fan_on_sec", "팬 ON", "s", 0, SEC_HI),
    Field(38, 1, "fan_off_sec", "팬 OFF", "s", 0, SEC_HI),
    Field(39, 1, "spray_time_sec", "스프레이 시간", "s", 0, SEC_HI),
    Field(40, 1, "spray_power", "스프레이 출력", "%", 0, 100),
    # stage 2: drying
    Field(41, 2, "dry_minutes", "건조 시간", "분", 0, MIN_HI),
    Field(42, 2, "oven_min", "오븐 하한", "°C", 0, TEMP_HI),
    Field(43, 2, "oven_max", "오븐 상한", "°C", 0, TEMP_HI),
    Field(44, 2, "oven_error_pct", "온도 허용 오차", "%", 0, 100),
    Field(45, 2, "heater_on_sec", "히터 ON", "s", 0, SEC_HI),
    Field(46, 2, "heater_off_sec", "히터 OFF", "s", 0, SEC_HI),
    # stage 3: holding
    Field(47, 3, "hold_minutes", "보온 시간", "분", 0, MIN_HI),
    Field(48, 3, "oven_min", "오븐 하한", "°C", 0, TEMP_HI),
    Field(49, 3, "oven_max", "오븐 상한", "°C", 0, TEMP_HI),
    Field(50, 3, "oven_error_pct", "온도 허용 오차", "%", 0, 100),
    Field(51, 3, "heater_on_sec", "히터 ON", "s", 0, SEC_HI),
    Field(52, 3, "heater_off_sec", "히터 OFF", "s", 0, SEC_HI),
]
FIELD_BY_ID = {f.fid: f for f in FIELDS}
FIELD_BY_STAGE_KEY = {(f.stage, f.key): f for f in FIELDS}

Values = dict[int, int]      # field id -> value


# ---------------------------------------------------------------- validation
def validate(v: Values) -> list[str]:
    """Mirror of ConfigManager::validateRecipeProfile. Returns error messages (empty = ok)."""
    errs: list[str] = []

    def g(fid: int) -> int:
        return int(v.get(fid, 0))

    for f in FIELDS:
        if f.fid in v and not (f.lo <= g(f.fid) <= (len(f.choices) - 1 if f.choices else f.hi)):
            errs.append(f"{STAGES[f.stage][1]} · {f.label}: 범위 밖 ({g(f.fid)})")
    return errs + board_rules(v)


def board_rules(v: Values) -> list[str]:
    """Only the checks ConfigManager::validateRecipeProfile does (no UI range limits)."""
    errs: list[str] = []

    def g(fid: int) -> int:
        return int(v.get(fid, 0))

    if g(21) > 3 or g(22) > 1 or g(25) > 1 or g(26) > 100 or g(40) > 100:
        errs.append("연료/스모크/펌프/출력 값이 허용 범위를 벗어났습니다")
    if max(g(34), g(44), g(50)) > 100:
        errs.append("온도 허용 오차는 100% 이하여야 합니다")
    if g(27) >= g(28):
        errs.append("점화 · 재점화 T1 은 T2 보다 작아야 합니다")
    for stage, lo, hi in ((1, 32, 33), (2, 42, 43), (3, 48, 49)):
        if g(lo) >= g(hi):
            errs.append(f"{STAGES[stage][1]} · 오븐 하한은 상한보다 작아야 합니다")
    return errs


def order_changes(current: Values, target: Values) -> list[tuple[int, int]] | None:
    """Order field writes so every intermediate profile passes validation.

    The firmware validates the whole profile after each single-field write
    (ConfigManager::setRecipeField), e.g. raising both oven_min and oven_max above the
    old max needs oven_max first. Returns None if no valid order exists.
    """
    work = dict(current)
    pending = [(fid, val) for fid, val in target.items() if current.get(fid) != val]
    out: list[tuple[int, int]] = []
    while pending:
        for i, (fid, val) in enumerate(pending):
            trial = dict(work)
            trial[fid] = val
            if not board_rules(trial):
                work = trial
                out.append(pending.pop(i))
                break
        else:
            return None
    return out


# ---------------------------------------------------------------- commands
def cmd_set_field(fid: int, recipe: int, value: int) -> str:
    return f"ba+set={fid},{recipe},{value}"


def cmd_read(recipe: int) -> str:
    return f"ba+get=20,{recipe},0"


def cmd_select(recipe: int) -> str:
    return f"ba+set=20,{recipe},0"


def cmd_start(recipe: int) -> str:
    """Select recipe, print it once and start (FIRE if smoke_enable else HEAT)."""
    return f"ba+run=1,{recipe},0"


# ---------------------------------------------------------------- board replies
# ba+get=20 prints (BOPDrv .ino, case 20):
#   [RECIPE] index=0 fuel_type=0
#   [RECIPE][IGN] smoke=1 ignite_t1=.. ignite_t2=.. pump_cond=.. pump_power=.. reignite_t1=.. ...
#   [RECIPE][COOK] min=.. max=.. err_pct=.. cook_min=.. heater_on=.. heater_off=.. fan_on=.. ...
#   [RECIPE][DRY]  min=.. max=.. err_pct=.. dry_min=.. heater_on=.. heater_off=..
#   [RECIPE][HOLD] min=.. max=.. err_pct=.. hold_min=.. heater_on=.. heater_off=..
_TEXT_KEYS: dict[str, dict[str, int]] = {
    "": {"fuel_type": 21},
    "IGN": {"smoke": 22, "ignite_t1": 23, "ignite_t2": 24, "pump_cond": 25, "pump_power": 26,
            "reignite_t1": 27, "reignite_t2": 28, "pump_on": 29, "pump_off": 30},
    "COOK": {"cook_min": 31, "min": 32, "max": 33, "err_pct": 34, "heater_on": 35, "heater_off": 36,
             "fan_on": 37, "fan_off": 38, "spray_t": 39, "spray_p": 40},
    "DRY": {"dry_min": 41, "min": 42, "max": 43, "err_pct": 44, "heater_on": 45, "heater_off": 46},
    "HOLD": {"hold_min": 47, "min": 48, "max": 49, "err_pct": 50, "heater_on": 51, "heater_off": 52},
}
_TEXT_RE = re.compile(r"^\[RECIPE\](?:\[(IGN|COOK|DRY|HOLD)\])?\s+(.*)$")
_KV_RE = re.compile(r"(\w+)=(-?\d+)")


class RecipeTextParser:
    """Collects the 5-line ba+get=20 reply. feed() returns (index, values) when complete."""

    def __init__(self) -> None:
        self._index: int | None = None
        self._vals: Values = {}

    def feed(self, line: str) -> tuple[int, Values] | None:
        m = _TEXT_RE.match(line.strip())
        if not m:
            return None
        section = m.group(1) or ""
        kv = {k: int(v) for k, v in _KV_RE.findall(m.group(2))}
        if section == "":
            if "index" not in kv:
                return None
            self._index = kv["index"]
            self._vals = {}
        elif self._index is None:
            return None
        for k, fid in _TEXT_KEYS[section].items():
            if k in kv:
                self._vals[fid] = kv[k]
        if section == "HOLD":
            idx, vals = self._index, self._vals
            self._index, self._vals = None, {}
            if len(vals) == len(FIELDS):
                return idx, vals
        return None


def from_recipe_json(obj: dict[str, Any]) -> tuple[int, Values] | None:
    """Parse the recipe JSON printed by ba+run=1,<n>,0 ({"recipe_no":n,"stages":[...]})."""
    if "recipe_no" not in obj or not isinstance(obj.get("stages"), list):
        return None
    vals: Values = {}
    for st in obj["stages"]:
        if not isinstance(st, dict):
            continue
        stage = st.get("stage_no")
        for key, v in st.items():
            f = FIELD_BY_STAGE_KEY.get((stage, key))
            if f is not None and isinstance(v, (int, float)):
                vals[f.fid] = int(v)
    try:
        return int(obj["recipe_no"]), vals
    except (TypeError, ValueError):
        return None


def to_stage_dicts(v: Values) -> list[dict[str, int]]:
    """Values -> [{"stage_no":0,...},...] (same shape as the firmware recipe JSON)."""
    out = [{"stage_no": s} for s, _, _ in STAGES]
    for f in FIELDS:
        if f.fid in v:
            out[f.stage][f.key] = v[f.fid]
    return out


def recipe_name(idx: int) -> str:
    return RECIPE_NAMES[idx] if 0 <= idx < len(RECIPE_NAMES) else f"Recipe {idx}"


# ---------------------------------------------------------------- firmware defaults
# ConfigManager::setDefaultRecipeProfile (same for every recipe index).
DEFAULTS: Values = {
    21: 0,
    22: 1, 23: 120, 24: 140, 25: 1, 26: 60, 27: 90, 28: 110, 29: 6, 30: 12,
    31: 480, 32: 105, 33: 125, 34: 5, 35: 8, 36: 18, 37: 20, 38: 15, 39: 5, 40: 40,
    41: 120, 42: 65, 43: 80, 44: 5, 45: 6, 46: 20,
    47: 180, 48: 60, 49: 70, 50: 4, 51: 5, 52: 24,
}
assert set(DEFAULTS) == set(FIELD_BY_ID) and not validate(DEFAULTS)

_PAIRS = [(27, 28), (32, 33), (42, 43), (48, 49)]     # (lo, hi): firmware requires lo < hi
_TEMP_HI = 65535                                        # uint16 max: above any stored lo


def blind_order(target: Values) -> list[tuple[int, int]]:
    """Write order that is valid from ANY profile the board can hold (board values unknown).

    The board only keeps valid profiles (load() falls back to defaults otherwise), so every
    stored lo < hi <= 65535. Raising each hi to 65535 first keeps lo < hi while the lo
    fields and everything else are written; the his are set to their targets last.
    """
    his = {hi for _, hi in _PAIRS}
    first = [(hi, _TEMP_HI) for _, hi in _PAIRS]
    middle = [(fid, v) for fid, v in sorted(target.items()) if fid not in his]
    last = [(hi, target[hi]) for _, hi in _PAIRS if hi in target]
    return first + middle + last
