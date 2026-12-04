"""운전 탭 '장비 화면': 훈연기 + BBQ 통 그림 위에 센서 값과 출력(ON/OFF) 상태를 그린다.

Positions are logical coordinates in a W x H canvas, scaled to the widget.
Channel meaning follows core/channels.py (src/batagota.h enums):
  TC   0 이그니터 근접 (이그니터 가열 확인), 1 이그니터 원거리 (펠릿 점화 확인),
       2 오븐 전면(훈연 입구), 3 오븐 후면
  NTC  0..3 고기 프로브, 4 BBQ 통, 5 장비 외부
  Relay 0/1 HEATER, 2 IGNITOR, 3 AIRPUMP, 4 DC_AIR(배기), 5 LIQ_PUMP(스프레이), 6 DC_FAN
  FET  0 FAN_AIR, 1 FAN_SMOKE (BBQ 통 연기 -> 워터 스프레이 에어필터 -> 외부)
Smoke path: 훈연기 하단 우측(이그니터 옆) -> 훈연 공급 배관 -> BBQ 통 좌측 상단.
Gas sensors (CO / 분진 / 가연성 가스) are drawn but not mapped to an ADC channel yet: set GAS_SENSORS.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6 import QtCore, QtGui, QtWidgets

from core import channels as ch
from ui import theme

W, H = 1190.0, 600.0

TONES = {"fire": "#ff7a2f", "heat": "#ff5a4f", "air": "#2fbf71", "liquid": "#38b6ff"}
OFF_COLOR = "#6b7383"
TAG_BG = "#252a34"
METAL = "#3a4150"
METAL_LIGHT = "#4a5263"


@dataclass(frozen=True)
class Act:
    """Output drawn as an icon; colored while ON, clickable in manual mode."""
    key: str
    title: str
    desc: str
    group: str            # "relay" | "fet"
    idx: int
    kind: str             # pump | fan | ignitor | heater
    tone: str             # TONES key
    rect: tuple[float, float, float, float]


@dataclass(frozen=True)
class Probe:
    """Temperature value tag, with a line to the sensor point (dot)."""
    title: str
    desc: str
    group: str            # "tc" | "temp"
    idx: int
    tag: tuple[float, float]
    dot: tuple[float, float] | None
    width: float = 118.0
    anchor_x: float | None = None     # x where the line leaves the tag (default: tag center)
    ignite: int | None = None         # 0/1: TC1/TC2 tag also shows the ignition minimum (recipe T1/T2)


# Smoke generator (burn zone, left -> right): AIR PUMP pipe -> IGNITOR -> TC1 (근접) ... TC2 (원거리).
# TC1 sees the ignitor heating up; TC2, away from the ignitor, rises only once the pellets have caught.
IGN_RECT = (112, 424, 40, 42)
TC_NEAR_DOT = (168, 445)
TC_FAR_DOT = (262, 424)
# Smoke supply pipe: generator bottom-right (beside the ignitor) -> BBQ chamber top-left.
SUPPLY_PATH = [(300, 466), (332, 466), (332, 162), (372, 162)]
PIPE_W = 24.0
# Smoke removal (right of the chamber): chamber -> FAN SMOKE -> water spray air filter -> outside.
SCRUB = (1050, 200, 130, 300)                  # tower x, y, w, h
SCRUB_DUCT_Y = 412.0                           # chamber -> tower duct center line
SCRUB_OUT_X = 1150.0                           # clean-air outlet on the tower top
SPRAY_X = [1078.0, 1115.0, 1152.0]
SPRAY_Y = 262.0

ACTS = [
    Act("airpump", "AIR PUMP", "점화부(IGNITOR)에 공기 공급", "relay", 3, "pump", "air", (16, 421, 50, 50)),
    Act("ignitor", "IGNITOR", "펠릿 점화기 · 옆에 TC1(근접), 떨어진 곳에 TC2(원거리)", "relay", 2, "ignitor", "fire",
        IGN_RECT),
    Act("dc_air", "DC AIR", "BBQ 통 내부 연기 배출", "relay", 4, "fan", "air", (858, 70, 44, 44)),
    Act("liq", "LIQ PUMP", "과일주스 스프레이 펌프", "relay", 5, "pump", "liquid", (674, 60, 48, 48)),
    Act("heater1", "HEATER 1", "BBQ 통 히터 (위치는 추정)", "relay", 0, "heater", "heat", (420, 458, 190, 24)),
    Act("heater2", "HEATER 2", "BBQ 통 히터 (위치는 추정)", "relay", 1, "heater", "heat", (650, 458, 190, 24)),
    Act("fan_smoke", "FAN SMOKE", "BBQ 통 연기를 스모크 제거 장치(워터 스프레이 에어필터)로 뽑아 정화 후 외부 배출",
        "fet", 1, "fan", "air", (987, SCRUB_DUCT_Y - 18, 36, 36)),
    # not placed yet (위치 정보를 받으면 그림 안으로 옮김)
    Act("dc_fan", "DC FAN", "Relay 6 (위치 미정)", "relay", 6, "fan", "air", (640, 552, 32, 32)),
    Act("fan_air", "FAN AIR", "FET 0 (위치 미정)", "fet", 0, "fan", "air", (790, 552, 32, 32)),
]
EXTRA_KEYS = {"dc_fan", "fan_air"}

MEAT_X = [455.0, 570.0, 685.0, 800.0]
MEAT_Y = 362.0

PROBES = [
    Probe("TC1 · 이그니터 근접", "열전대 TC1: 이그니터 바로 옆 — 이그니터 가열(온도 상승) 확인", "tc", 0,
          (20, 518), TC_NEAR_DOT, 152, TC_NEAR_DOT[0], 0),
    Probe("TC2 · 이그니터 원거리", "열전대 TC2: 이그니터에서 떨어진 곳 — 펠릿 점화(불씨 전파) 확인", "tc", 1,
          (180, 518), TC_FAR_DOT, 152, TC_FAR_DOT[0], 1),
    Probe("TC3 · 오븐 전면", "열전대 TC3: 훈연 입구 쪽 (오븐 전면)", "tc", 2, (390, 140), (400, 214), 128),
    Probe("TC4 · 오븐 후면", "열전대 TC4: 훈연 입구에서 먼 곳 (오븐 후면)", "tc", 3, (820, 140), (942, 250), 128,
          936),
    Probe("BBQ 통", "NTC 5: BBQ 통 온도", "temp", 4, (530, 140), (560, 250), 120),
    Probe("장비 외부", "NTC 6: 장비 외부 온도", "temp", 5, (1050, 16), None, 124),
] + [Probe(f"고기 {i + 1}", f"NTC {i + 1}: 고기 프로브 {i + 1} (내부 온도)", "temp", i,
           (MEAT_X[i] - 55, 392), (MEAT_X[i] + 6, MEAT_Y), 110) for i in range(4)]

# (label, description, ADC channel or None, unit). Fill in the channel when the wiring is known.
GAS_SENSORS = [("CO", "일산화탄소", None, "V"), ("분진", "분진 (PM)", None, "V"), ("가연성", "폭발성 가스", None, "V")]
GAS_RECT = (874, 278, 80, 48)          # first chip; next ones 56 below

LED_POS = (16.0, 14.0)                # top-left LED / BUZZER indicators (out.ld)

TAG_H = 52.0
TAG_H_IGNITE = 74.0                   # TC1 / TC2: extra line "점화 최소 …"


def _temp_color(v: float | None) -> str:
    if v is None:
        return theme.MUTED
    if v < 50:
        return "#8fb8ff"
    if v < 120:
        return theme.TEXT
    if v < 220:
        return theme.WARN
    return theme.ERR


class BbqDiagram(QtWidgets.QWidget):
    toggle = QtCore.Signal(int, int, int)          # set code (ch.SET_RELAY / SET_FET), channel, value

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(620, 390)
        self.manual = False
        self._vals: dict[str, list[Any]] = {"tc": [], "temp": [], "adc": [], "relay": [], "fet": [], "led": []}
        self._ignite_min: list[float | None] = [None, None]     # recipe ignite_t1 / ignite_t2 (°C)
        self._hover: Act | Probe | None = None
        self._phase = 0
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(1000, 620)

    # ------------------------------------------------------------------ data
    def set_values(self, **groups: Any) -> None:
        """set_values(tc=[...], temp=[...], adc=[...], relay=[bits], fet=[bits]); missing groups are kept."""
        changed = False
        for k, v in groups.items():
            if k in self._vals and isinstance(v, list) and v != self._vals[k]:
                self._vals[k] = list(v)
                changed = True
        if changed:
            anim = any(self.state(a) for a in ACTS)
            if anim and not self._timer.isActive():
                self._timer.start()
            elif not anim:
                self._timer.stop()
            self.update()

    def set_ignite_min(self, t1: float | None, t2: float | None) -> None:
        """Ignition minimums: TC1 (근접) must reach t1 (ignitor heating), TC2 (원거리) t2 (pellets lit)."""
        new = [None if v is None or v != v else float(v) for v in (t1, t2)]   # v != v: NaN
        if new != self._ignite_min:
            self._ignite_min = new
            self.update()

    def clear(self) -> None:
        for k in self._vals:
            self._vals[k] = []
        self._timer.stop()
        self.update()

    def _get(self, group: str, idx: int | None) -> Any:
        vals = self._vals.get(group, [])
        return vals[idx] if idx is not None and 0 <= idx < len(vals) else None

    def state(self, a: Act) -> bool | None:
        v = self._get(a.group, a.idx)
        return None if v is None else bool(v)

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._phase = (self._phase + 1) % 3600
        self.update()

    # ------------------------------------------------------------------ geometry
    def _transform(self) -> QtGui.QTransform:
        s = min(self.width() / W, self.height() / H)
        t = QtGui.QTransform()
        t.translate((self.width() - W * s) / 2, (self.height() - H * s) / 2)
        t.scale(s, s)
        return t

    @staticmethod
    def _tag_rect(p: Probe) -> QtCore.QRectF:
        return QtCore.QRectF(p.tag[0], p.tag[1], p.width, TAG_H_IGNITE if p.ignite is not None else TAG_H)

    def _hit(self, pos: QtCore.QPointF) -> Act | Probe | None:
        inv, ok = self._transform().inverted()
        if not ok:
            return None
        q = inv.map(pos)
        for a in ACTS:
            if QtCore.QRectF(*a.rect).adjusted(-6, -6, 6, 22).contains(q):
                return a
        for p in PROBES:
            if self._tag_rect(p).contains(q):
                return p
        return None

    def mouseMoveEvent(self, e: QtGui.QMouseEvent) -> None:
        h = self._hit(e.position())
        if h is not self._hover:
            self._hover = h
            self.update()
        clickable = isinstance(h, Act) and self.manual and self.state(h) is not None
        self.setCursor(QtCore.Qt.PointingHandCursor if clickable else QtCore.Qt.ArrowCursor)
        if h is None:
            QtWidgets.QToolTip.hideText()
        else:
            QtWidgets.QToolTip.showText(e.globalPosition().toPoint(), self._tooltip(h), self)

    def leaveEvent(self, e: QtCore.QEvent) -> None:
        self._hover = None
        self.update()

    def mousePressEvent(self, e: QtGui.QMouseEvent) -> None:
        h = self._hit(e.position())
        if e.button() != QtCore.Qt.LeftButton or not isinstance(h, Act) or not self.manual:
            return
        st = self.state(h)
        if st is None:
            return
        code = ch.SET_RELAY if h.group == "relay" else ch.SET_FET
        self.toggle.emit(code, h.idx, 0 if st else 1)

    def _tooltip(self, h: Act | Probe) -> str:
        if isinstance(h, Act):
            st = self.state(h)
            s = "미수신" if st is None else ("ON (동작 중)" if st else "OFF")
            tip = f"<b>{h.title}</b> — {h.desc}<br>{h.group.upper()} ch{h.idx}: <b>{s}</b>"
            if st is not None:
                tip += "<br>클릭하면 ON/OFF 전환" if self.manual else "<br>(출력 수동 제어를 켜면 클릭으로 전환)"
            return tip
        v = self._get(h.group, h.idx)
        tip = f"<b>{h.title}</b><br>{h.desc}<br>{'-' if v is None else f'{v:.1f} °C'}"
        if h.ignite is not None:
            m = self._ignite_min[h.ignite]
            tip += f"<br>점화 최소 온도 (레시피 T{h.ignite + 1}): {'-' if m is None else f'{m:.0f} °C'}"
        return tip

    # ------------------------------------------------------------------ paint
    def paintEvent(self, e: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setTransform(self._transform())
        self._draw_body(p)
        self._draw_smoke(p)
        for a in ACTS:
            self._draw_act(p, a)
        self._draw_gas(p)
        for pr in PROBES:
            self._draw_probe(p, pr)
        self._draw_leds(p)
        p.end()

    def _draw_leds(self, p: QtGui.QPainter) -> None:
        """Top-left: board LED / BUZZER states (out.ld) as indicator dots, no frame."""
        x, y = LED_POS
        self._text(p, (x, y, 40, 22), "LED", theme.MUTED, 13, True, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        x += 44
        for i, name in enumerate(ch.LED_NAMES):
            v = self._get("led", i)
            c = QtCore.QPointF(x + 8, y + 11)
            if v is None:
                p.setPen(QtGui.QPen(QtGui.QColor(theme.MUTED), 1.2, QtCore.Qt.DashLine))
                p.setBrush(QtCore.Qt.NoBrush)
            elif v:
                g = QtGui.QRadialGradient(c, 14)
                g.setColorAt(0, QtGui.QColor(theme.OK))
                g.setColorAt(1, QtGui.QColor(0, 0, 0, 0))
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(g)
                p.drawEllipse(c, 14, 14)           # glow
                p.setPen(QtGui.QPen(QtGui.QColor("#1a1d23"), 1.2))
                p.setBrush(QtGui.QColor(theme.OK))
            else:
                p.setPen(QtGui.QPen(QtGui.QColor(theme.BORDER), 1.2))
                p.setBrush(QtGui.QColor(OFF_COLOR))
            p.drawEllipse(c, 7, 7)
            col = theme.TEXT if v else theme.MUTED
            self._text(p, (x + 19, y, 90, 22), name, col, 12, bool(v), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
            x += 19 + p.fontMetrics().horizontalAdvance(name) + 16

    def _font(self, p: QtGui.QPainter, px: int, bold: bool = False) -> None:
        f = QtGui.QFont(theme.FONT_FAMILY)
        f.setPixelSize(px)
        f.setBold(bold)
        p.setFont(f)

    def _text(self, p: QtGui.QPainter, rect: tuple[float, float, float, float], text: str, color: str,
              px: int = 12, bold: bool = False, align: QtCore.Qt.AlignmentFlag = QtCore.Qt.AlignCenter) -> None:
        self._font(p, px, bold)
        p.setPen(QtGui.QColor(color))
        p.drawText(QtCore.QRectF(*rect), int(align), text)

    def _on(self, key: str) -> bool:
        a = next(x for x in ACTS if x.key == key)
        return bool(self.state(a))

    def _draw_body(self, p: QtGui.QPainter) -> None:
        pen = QtGui.QPen(QtGui.QColor(METAL_LIGHT), 2)
        # ---- smoke generator: hopper + body + burn zone
        p.setPen(pen)
        p.setBrush(QtGui.QColor("#2a2f39"))
        hopper = QtGui.QPolygonF([QtCore.QPointF(100, 112), QtCore.QPointF(280, 112),
                                  QtCore.QPointF(250, 250), QtCore.QPointF(130, 250)])
        p.drawPolygon(hopper)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#6b5236"))
        for i in range(9):                         # pellets
            for j in range(3):
                p.drawEllipse(QtCore.QPointF(145 + i * 11 + (j % 2) * 5, 222 - j * 9), 4, 3)
        self._text(p, (100, 118, 180, 24), "펠릿 호퍼", theme.MUTED, 14)
        p.setPen(pen)
        p.setBrush(QtGui.QColor(METAL))
        p.drawRoundedRect(QtCore.QRectF(80, 250, 220, 262), 10, 10)
        self._text(p, (80, 256, 220, 22), "훈연기 (스모크 발생)", theme.TEXT, 15, True)
        burn = QtCore.QRectF(95, 392, 190, 104)
        p.setBrush(QtGui.QColor("#1c1f26"))
        p.setPen(QtGui.QPen(QtGui.QColor("#555d6e"), 1.5, QtCore.Qt.DashLine))
        p.drawRoundedRect(burn, 8, 8)
        self._text(p, (101, 395, 120, 20), "연소부", theme.MUTED, 13, align=QtCore.Qt.AlignLeft)
        # air pipe from AIR PUMP into the burn zone, towards the ignitor
        air_on = self._on("airpump")
        p.setPen(QtGui.QPen(QtGui.QColor(TONES["air"] if air_on else "#4a5263"), 5))
        p.drawLine(QtCore.QPointF(66, 446), QtCore.QPointF(IGN_RECT[0], 446))
        # TC1 / TC2: distance from the ignitor (near = ignitor heating, far = pellets caught fire)
        for (x, y), txt in ((TC_NEAR_DOT, "근접"), (TC_FAR_DOT, "원거리")):
            self._text(p, (x - 30, y - 26, 60, 16), txt, theme.MUTED, 11, True)
        # ---- smoke supply pipe: generator bottom-right (beside the ignitor) -> chamber top-left
        self._pipe(p, SUPPLY_PATH, PIPE_W)
        self._text(p, (300, 482, 70, 18), "훈연 공급", theme.MUTED, 12)
        # ---- BBQ chamber
        p.setPen(QtGui.QPen(QtGui.QColor(METAL_LIGHT), 2.5))
        p.setBrush(QtGui.QColor("#2b303a"))
        p.drawRoundedRect(QtCore.QRectF(370, 128, 590, 384), 26, 26)
        self._text(p, (372, 100, 260, 26), "BBQ 통", theme.TEXT, 17, True, QtCore.Qt.AlignLeft)
        self._text(p, (374, 516, 200, 20), "◀ 전면 (훈연 입구)", theme.MUTED, 13, align=QtCore.Qt.AlignLeft)
        self._text(p, (756, 516, 200, 20), "후면 ▶", theme.MUTED, 13, align=QtCore.Qt.AlignRight)
        # exhaust chimney (DC AIR) and spray line (LIQ PUMP)
        p.setPen(pen)
        p.setBrush(QtGui.QColor(METAL))
        p.drawRect(QtCore.QRectF(852, 62, 56, 66))
        liq_on = self._on("liq")
        p.setPen(QtGui.QPen(QtGui.QColor(TONES["liquid"] if liq_on else "#4a5263"), 4))
        p.drawLine(QtCore.QPointF(698, 108), QtCore.QPointF(698, 150))
        p.setPen(QtGui.QPen(QtGui.QColor(METAL_LIGHT), 1.5))
        p.setBrush(QtGui.QColor(TONES["liquid"] if liq_on else "#4a5263"))
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(690, 150), QtCore.QPointF(706, 150),
                                       QtCore.QPointF(712, 162), QtCore.QPointF(684, 162)]))
        if liq_on:                                  # falling droplets
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(TONES["liquid"]))
            for k in range(6):
                dy = (self._phase * 4 + k * 17) % 100
                dx = (k - 2.5) * 7 * (dy / 100 + 0.4)
                p.drawEllipse(QtCore.QPointF(698 + dx, 168 + dy), 2.4, 3.2)
        # grill rack and meat with probes
        p.setPen(QtGui.QPen(QtGui.QColor("#8a93a5"), 2))
        p.drawLine(QtCore.QPointF(390, 382), QtCore.QPointF(866, 382))
        for x in range(400, 866, 24):
            p.drawLine(QtCore.QPointF(x, 378), QtCore.QPointF(x, 386))
        for i, mx in enumerate(MEAT_X):
            g = QtGui.QLinearGradient(mx, MEAT_Y - 18, mx, MEAT_Y + 18)
            g.setColorAt(0, QtGui.QColor("#a0523d"))
            g.setColorAt(1, QtGui.QColor("#6e3326"))
            p.setPen(QtGui.QPen(QtGui.QColor("#4a2219"), 1.5))
            p.setBrush(g)
            p.drawRoundedRect(QtCore.QRectF(mx - 48, MEAT_Y - 17, 96, 34), 14, 14)
            p.setPen(QtGui.QPen(QtGui.QColor("#c9ced8"), 2))      # probe
            p.drawLine(QtCore.QPointF(mx + 6, MEAT_Y), QtCore.QPointF(mx + 30, MEAT_Y - 40))
            p.setBrush(QtGui.QColor("#c9ced8"))
            p.drawEllipse(QtCore.QPointF(mx + 32, MEAT_Y - 43), 4, 4)
        self._draw_scrubber(p)
        self._text(p, (480, 558, 150, 20), "위치 미정 출력 ▶", theme.MUTED, 13, align=QtCore.Qt.AlignRight)

    def _pipe(self, p: QtGui.QPainter, pts: list[tuple[float, float]], width: float) -> None:
        path = QtGui.QPainterPath(QtCore.QPointF(*pts[0]))
        for pt in pts[1:]:
            path.lineTo(*pt)
        p.setBrush(QtCore.Qt.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor(METAL_LIGHT), width + 4, QtCore.Qt.SolidLine, QtCore.Qt.FlatCap,
                            QtCore.Qt.MiterJoin))
        p.drawPath(path)
        p.setPen(QtGui.QPen(QtGui.QColor(METAL), width, QtCore.Qt.SolidLine, QtCore.Qt.FlatCap,
                            QtCore.Qt.MiterJoin))
        p.drawPath(path)

    @staticmethod
    def _along(pts: list[tuple[float, float]], t: float) -> QtCore.QPointF:
        """Point at fraction t (0..1) of the polyline length."""
        segs = [(a, b, ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5) for a, b in zip(pts, pts[1:])]
        d = max(0.0, min(1.0, t)) * sum(seg[2] for seg in segs)
        for a, b, length in segs:
            if d <= length:
                f = d / length if length else 0.0
                return QtCore.QPointF(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
            d -= length
        return QtCore.QPointF(*pts[-1])

    def _draw_scrubber(self, p: QtGui.QPainter) -> None:
        """Smoke removal: chamber -> FAN SMOKE -> water spray air filter (wet scrubber) -> outside."""
        x, y, w, h = SCRUB
        on = self._on("fan_smoke")
        # duct chamber -> tower, and clean-air outlet on the tower top
        self._pipe(p, [(958, SCRUB_DUCT_Y), (x + 2, SCRUB_DUCT_Y)], PIPE_W)
        self._pipe(p, [(SCRUB_OUT_X, y + 2), (SCRUB_OUT_X, 112)], 20)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(TONES["air"] if on else METAL_LIGHT))
        p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(SCRUB_OUT_X - 14, 112), QtCore.QPointF(SCRUB_OUT_X + 14, 112),
                                       QtCore.QPointF(SCRUB_OUT_X, 96)]))
        self._text(p, (x - 30, 120, SCRUB_OUT_X - x + 16, 18), "외부 배출", theme.TEXT, 12, True,
                   QtCore.Qt.AlignRight)
        self._text(p, (x - 30, 138, SCRUB_OUT_X - x + 16, 18), "(정화 공기)", theme.MUTED, 11,
                   align=QtCore.Qt.AlignRight)
        # tower
        p.setPen(QtGui.QPen(QtGui.QColor(METAL_LIGHT), 2))
        p.setBrush(QtGui.QColor("#2b303a"))
        p.drawRoundedRect(QtCore.QRectF(x, y, w, h), 12, 12)
        self._text(p, (x, y + 6, w, 18), "스모크 제거 장치", theme.TEXT, 13, True)
        self._text(p, (x, y + 24, w, 16), "워터 스프레이 에어필터", theme.MUTED, 11)
        # water sump
        sump = QtCore.QRectF(x + 3, y + h - 50, w - 6, 47)
        wc = QtGui.QColor(TONES["liquid"])
        wc.setAlpha(70)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(wc)
        p.drawRoundedRect(sump, 9, 9)
        wave = QtGui.QPainterPath(QtCore.QPointF(sump.left(), sump.top()))
        for i in range(1, 13):
            wave.lineTo(sump.left() + i * sump.width() / 12, sump.top() + (3 if i % 2 else -1))
        p.setPen(QtGui.QPen(QtGui.QColor(TONES["liquid"]), 1.5))
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawPath(wave)
        self._text(p, (sump.x(), sump.y() + 14, sump.width(), 20), "물 (순환)", "#9fd8ff", 12, True)
        # spray header + nozzles
        p.setPen(QtGui.QPen(QtGui.QColor(TONES["liquid"] if on else "#4a5263"), 4))
        p.drawLine(QtCore.QPointF(x + 10, SPRAY_Y - 10), QtCore.QPointF(x + w - 10, SPRAY_Y - 10))
        p.setPen(QtGui.QPen(QtGui.QColor(METAL_LIGHT), 1.2))
        p.setBrush(QtGui.QColor(TONES["liquid"] if on else "#4a5263"))
        for sx in SPRAY_X:
            p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(sx - 6, SPRAY_Y - 8), QtCore.QPointF(sx + 6, SPRAY_Y - 8),
                                           QtCore.QPointF(sx + 9, SPRAY_Y + 2), QtCore.QPointF(sx - 9, SPRAY_Y + 2)]))
        drop = QtGui.QColor(TONES["liquid"])
        drop.setAlpha(220 if on else 70)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(drop)
        span = y + h - 54 - (SPRAY_Y + 6)
        for sx in SPRAY_X:                          # spray cones (moving while FAN SMOKE runs)
            for k in range(5):
                dy = ((self._phase * 5 if on else 0) + k * span / 5) % span
                for side in (-1, 0, 1):
                    p.drawEllipse(QtCore.QPointF(sx + side * dy * 0.16, SPRAY_Y + 6 + dy), 1.8, 2.6)

    def _draw_smoke(self, p: QtGui.QPainter) -> None:
        on = self._on("airpump") or self._on("ignitor")
        p.setPen(QtCore.Qt.NoPen)
        if on:                                      # supply pipe: generator bottom-right -> chamber top-left
            n = 9
            for k in range(n):
                t = (self._phase * 0.012 + k / n) % 1.0
                c = self._along(SUPPLY_PATH, t)
                p.setBrush(QtGui.QColor(200, 200, 210, 150))
                p.drawEllipse(c + QtCore.QPointF(((k % 3) - 1) * 3, ((k % 2) * 2 - 1) * 3), 6, 5)
        if self._on("fan_smoke"):                   # chamber -> scrubber: grey smoke, cleaned on the way up
            x, y, w, h = SCRUB
            for k in range(4):                      # duct
                px = 960 + (self._phase * 3 + k * 23) % (x - 960)
                p.setBrush(QtGui.QColor(150, 150, 160, 170))
                p.drawEllipse(QtCore.QPointF(px, SCRUB_DUCT_Y + ((k % 2) * 2 - 1) * 4), 6, 5)
            rise = SCRUB_DUCT_Y - (SPRAY_Y + 20)
            for k in range(6):                      # up through the spray: grey -> faint
                dy = (self._phase * 2 + k * rise / 6) % rise
                f = dy / rise
                g = int(150 + 80 * f)
                p.setBrush(QtGui.QColor(g, g, g + 10, int(170 * (1 - f)) + 20))
                p.drawEllipse(QtCore.QPointF(x + 30 + (k % 3) * 34, SCRUB_DUCT_Y - dy), 7 - 3 * f, 6 - 3 * f)
            for k in range(3):                      # clean air out of the top
                dy = (self._phase * 2 + k * 30) % 88
                p.setBrush(QtGui.QColor(220, 240, 255, max(90 - dy, 10)))
                p.drawEllipse(QtCore.QPointF(SCRUB_OUT_X, y - 4 - dy), 4, 3)
        if self._on("dc_air"):                      # chimney exhaust
            for k in range(4):
                dy = (self._phase * 2 + k * 14) % 56
                p.setBrush(QtGui.QColor(200, 200, 210, max(150 - dy * 2, 20)))
                p.drawEllipse(QtCore.QPointF(880 + ((k % 2) * 2 - 1) * dy * 0.25, 56 - dy), 5 + dy * 0.1, 4 + dy * 0.1)

    def _draw_act(self, p: QtGui.QPainter, a: Act) -> None:
        st = self.state(a)
        col = QtGui.QColor(TONES[a.tone] if st else OFF_COLOR)
        r = QtCore.QRectF(*a.rect)
        c = r.center()
        rad = min(r.width(), r.height()) / 2
        if self._hover is a:
            p.setPen(QtGui.QPen(QtGui.QColor(theme.ACCENT), 1.5))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-6, -6, 6, 22 if a.kind != "heater" else 6), 8, 8)
        if a.kind in ("pump", "fan"):
            p.setPen(QtGui.QPen(col, 2.5, QtCore.Qt.SolidLine if st is not None else QtCore.Qt.DashLine))
            fill = QtGui.QColor(col)
            fill.setAlpha(55 if st else 0)
            p.setBrush(QtGui.QColor("#1f232b"))
            p.drawEllipse(c, rad, rad)
            p.setBrush(fill)
            p.drawEllipse(c, rad, rad)
            p.save()
            p.translate(c)
            p.rotate((self._phase * 15) % 360 if st else 0)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(col)
            n = 3 if a.kind == "fan" else 4
            for _ in range(n):
                p.rotate(360 / n)
                if a.kind == "fan":
                    p.drawEllipse(QtCore.QRectF(-rad * 0.2, -rad * 0.86, rad * 0.4, rad * 0.74))
                else:
                    p.drawRoundedRect(QtCore.QRectF(-rad * 0.09, -rad * 0.72, rad * 0.18, rad * 0.62), 2, 2)
            p.drawEllipse(QtCore.QPointF(0, 0), rad * 0.18, rad * 0.18)
            p.restore()
        elif a.kind == "ignitor":
            if st:
                flick = 1.0 + 0.12 * ((self._phase % 6) / 6)
                g = QtGui.QRadialGradient(c, rad * 1.9 * flick)
                g.setColorAt(0, QtGui.QColor(255, 170, 60, 230))
                g.setColorAt(0.5, QtGui.QColor(255, 110, 30, 110))
                g.setColorAt(1, QtGui.QColor(255, 80, 20, 0))
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(g)
                p.drawEllipse(c, rad * 1.9 * flick, rad * 1.9 * flick)
            path = QtGui.QPainterPath(QtCore.QPointF(c.x(), r.top()))
            for i in range(1, 8):                   # heating coil
                path.lineTo(c.x() + (9 if i % 2 else -9), r.top() + i * r.height() / 8)
            path.lineTo(c.x(), r.bottom())
            p.setPen(QtGui.QPen(QtGui.QColor("#ffd27a") if st else col, 3,
                                QtCore.Qt.SolidLine if st is not None else QtCore.Qt.DashLine))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawPath(path)
        elif a.kind == "heater":
            if st:
                g = QtGui.QLinearGradient(r.left(), r.top() - 14, r.left(), r.bottom())
                g.setColorAt(0, QtGui.QColor(255, 90, 60, 0))
                g.setColorAt(1, QtGui.QColor(255, 90, 60, 90 + 30 * ((self._phase // 4) % 2)))
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(g)
                p.drawRoundedRect(r.adjusted(0, -14, 0, 0), 6, 6)
            path = QtGui.QPainterPath(QtCore.QPointF(r.left() + 4, c.y()))
            n = 16
            for i in range(1, n):
                path.lineTo(r.left() + 4 + i * (r.width() - 8) / n, r.top() + 3 if i % 2 else r.bottom() - 3)
            path.lineTo(r.right() - 4, c.y())
            p.setPen(QtGui.QPen(col, 3, QtCore.Qt.SolidLine if st is not None else QtCore.Qt.DashLine))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawPath(path)
        # label + state
        s_txt, s_col = ("-", theme.MUTED) if st is None else (("ON", TONES[a.tone]) if st else ("OFF", OFF_COLOR))
        if a.kind == "heater":
            self._text(p, (r.left(), r.bottom() + 1, r.width(), 20), f"{a.title}  {s_txt}", s_col if st else theme.MUTED,
                       13, True)
        elif a.key in EXTRA_KEYS:
            self._text(p, (r.right() + 8, r.top() - 1, 100, 20), a.title, theme.TEXT, 13, True, QtCore.Qt.AlignLeft)
            self._text(p, (r.right() + 8, r.top() + 18, 100, 20), s_txt, s_col, 13, True, QtCore.Qt.AlignLeft)
        else:
            lab = (c.x() - 60, r.bottom() + 3, 120, 20)
            if a.key == "dc_air":
                lab = (r.right() + 14, r.top() - 2, 110, 20)
            elif a.key == "fan_smoke":            # above: the duct runs left/right of the icon
                lab = (c.x() - 50, r.top() - 44, 100, 20)
            elif a.key == "liq":
                lab = (r.left() - 124, r.top() + 2, 118, 20)
            self._text(p, lab, a.title, theme.TEXT, 13, True,
                       QtCore.Qt.AlignLeft if a.key == "dc_air" else
                       (QtCore.Qt.AlignRight if a.key == "liq" else QtCore.Qt.AlignCenter))
            st_rect = (lab[0], lab[1] + 18, lab[2], 20)
            self._text(p, st_rect, s_txt, s_col, 13, True,
                       QtCore.Qt.AlignLeft if a.key == "dc_air" else
                       (QtCore.Qt.AlignRight if a.key == "liq" else QtCore.Qt.AlignCenter))

    def _draw_gas(self, p: QtGui.QPainter) -> None:
        x, y, w, h = GAS_RECT
        self._text(p, (x - 12, y - 24, w + 16, 20), "공기질", theme.MUTED, 13)
        for i, (lab, _, adc, unit) in enumerate(GAS_SENSORS):
            r = QtCore.QRectF(x, y + i * 56, w, h)
            p.setPen(QtGui.QPen(QtGui.QColor(theme.BORDER), 1.2))
            p.setBrush(QtGui.QColor(TAG_BG))
            p.drawRoundedRect(r, 8, 8)
            v = self._get("adc", adc)
            self._text(p, (r.x(), r.y() + 2, w, 20), lab, theme.MUTED, 13, True)
            if adc is None:
                self._text(p, (r.x(), r.y() + 22, w, 22), "미할당", "#6b7383", 13)
            else:
                self._text(p, (r.x(), r.y() + 21, w, 22), "-" if v is None else f"{v:.2f} {unit}", theme.TEXT, 14, True)

    def _draw_probe(self, p: QtGui.QPainter, pr: Probe) -> None:
        r = self._tag_rect(pr)
        v = self._get(pr.group, pr.idx)
        col = _temp_color(v)
        if pr.dot is not None:
            dot = QtCore.QPointF(*pr.dot)
            ax = r.center().x() if pr.anchor_x is None else pr.anchor_x
            anchor = QtCore.QPointF(ax, r.bottom() if dot.y() > r.bottom() else r.top())
            p.setPen(QtGui.QPen(QtGui.QColor(theme.MUTED), 1, QtCore.Qt.DotLine))
            p.drawLine(anchor, dot)
            p.setPen(QtGui.QPen(QtGui.QColor("#1a1d23"), 1.5))
            p.setBrush(QtGui.QColor(col if v is not None else "#8b93a3"))
            p.drawEllipse(dot, 5, 5)
        hover = self._hover is pr
        p.setPen(QtGui.QPen(QtGui.QColor(theme.ACCENT if hover else theme.BORDER), 1.5 if hover else 1.2))
        p.setBrush(QtGui.QColor(TAG_BG))
        p.drawRoundedRect(r, 8, 8)
        self._text(p, (r.x() + 8, r.y() + 3, r.width() - 12, 18), pr.title, theme.MUTED, 12,
                   align=QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        self._text(p, (r.x() + 8, r.y() + 21, r.width() - 12, 28), "-" if v is None else f"{v:.1f} °C",
                   col, 21, True, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        if pr.ignite is not None:
            self._draw_ignite_min(p, r, v, self._ignite_min[pr.ignite])

    def _draw_ignite_min(self, p: QtGui.QPainter, r: QtCore.QRectF, v: float | None, m: float | None) -> None:
        """Bottom line of the TC1/TC2 tag: ignition minimum and a bar of value / minimum."""
        y = r.y() + 52
        reached = v is not None and m is not None and v >= m
        txt = "점화 최소 -" if m is None else f"점화 최소 {m:.0f} °C" + ("  ✓" if reached else "")
        self._text(p, (r.x() + 8, y - 2, r.width() - 12, 14), txt, theme.OK if reached else theme.MUTED, 11,
                   reached, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        track = QtCore.QRectF(r.x() + 8, y + 13, r.width() - 16, 4)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#3a4150"))
        p.drawRoundedRect(track, 2, 2)
        if v is not None and m:
            f = max(0.0, min(1.0, v / m))
            p.setBrush(QtGui.QColor(theme.OK if reached else theme.WARN))
            p.drawRoundedRect(QtCore.QRectF(track.x(), track.y(), track.width() * f, track.height()), 2, 2)
