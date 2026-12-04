"""Draw the BATAGOTA monitor icon (BBQ grill: smoke, meat on the grate, glowing kettle) and write
assets/bbq_monitor.ico (16..256 px, PNG entries) and assets/bbq_monitor.png.

    .venv\\Scripts\\python.exe assets\\make_icon.py
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtCore, QtGui  # noqa: E402

HERE = Path(__file__).resolve().parent
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def draw(size: int) -> QtGui.QImage:
    img = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32)
    img.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(img)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.scale(size / 256.0, size / 256.0)
    small = size <= 24                        # fewer, bolder details at taskbar sizes
    P = QtCore.QPointF

    # background tile
    bg = QtGui.QLinearGradient(0, 0, 0, 256)
    bg.setColorAt(0, QtGui.QColor("#2d3340"))
    bg.setColorAt(1, QtGui.QColor("#15181e"))
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(QtCore.QRectF(8, 8, 240, 240), 52, 52)

    # smoke wisps
    pen = QtGui.QPen(QtGui.QColor(220, 225, 235, 230), 15 if small else 11, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(QtCore.Qt.NoBrush)
    for x in ((96, 160) if small else (84, 128, 172)):
        path = QtGui.QPainterPath(P(x, 104))
        path.cubicTo(P(x - 18, 86), P(x + 18, 70), P(x, 48))
        p.drawPath(path)

    # flames between grate and bowl (behind the bowl rim)
    for cx, h in ((92, 34), (128, 44), (164, 34)):
        fl = QtGui.QPainterPath(P(cx - 16, 150))
        fl.cubicTo(P(cx - 18, 136), P(cx - 4, 128), P(cx, 150 - h))
        fl.cubicTo(P(cx + 4, 128), P(cx + 18, 136), P(cx + 16, 150))
        fl.closeSubpath()
        g = QtGui.QLinearGradient(cx, 150 - h, cx, 150)
        g.setColorAt(0, QtGui.QColor("#ffd23f"))
        g.setColorAt(1, QtGui.QColor("#ff5a1f"))
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(g)
        p.drawPath(fl)

    # meat on the grate
    meat = QtGui.QLinearGradient(0, 112, 0, 138)
    meat.setColorAt(0, QtGui.QColor("#b5543a"))
    meat.setColorAt(1, QtGui.QColor("#6e2a1c"))
    p.setBrush(meat)
    p.setPen(QtGui.QPen(QtGui.QColor("#3d1610"), 3))
    p.drawRoundedRect(QtCore.QRectF(74, 110, 108, 30), 15, 15)
    if not small:                               # grill marks
        p.setPen(QtGui.QPen(QtGui.QColor("#3d1610"), 5, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
        for x in (100, 124, 148):
            p.drawLine(P(x, 116), P(x + 12, 134))

    # grate
    p.setPen(QtGui.QPen(QtGui.QColor("#c9ced8"), 9 if small else 7, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
    p.drawLine(P(52, 146), P(204, 146))

    # kettle bowl (glowing)
    bowl = QtGui.QPainterPath(P(48, 152))
    bowl.lineTo(208, 152)
    bowl.arcTo(QtCore.QRectF(48, 92, 160, 120), 0, -180)
    bowl.closeSubpath()
    g = QtGui.QLinearGradient(0, 152, 0, 212)
    g.setColorAt(0, QtGui.QColor("#ff7a2f"))
    g.setColorAt(1, QtGui.QColor("#b83a12"))
    p.setPen(QtGui.QPen(QtGui.QColor("#6b1f08"), 4))
    p.setBrush(g)
    p.drawPath(bowl)

    # legs
    p.setPen(QtGui.QPen(QtGui.QColor("#9aa2b1"), 11 if small else 9, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
    p.drawLine(P(92, 200), P(76, 232))
    p.drawLine(P(164, 200), P(180, 232))
    if not small:
        p.drawLine(P(128, 212), P(128, 236))
    p.end()
    return img


def png_bytes(img: QtGui.QImage) -> bytes:
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def write_ico(path: Path, images: list[tuple[int, bytes]]) -> None:
    """ICO container with PNG-compressed entries (Windows Vista and later)."""
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        b = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    path.write_bytes(head + entries + blobs)


def main() -> int:
    QtGui.QGuiApplication(sys.argv)
    images = [(s, png_bytes(draw(s))) for s in SIZES]
    write_ico(HERE / "bbq_monitor.ico", images)
    (HERE / "bbq_monitor.png").write_bytes(images[-1][1])
    print(f"wrote {HERE / 'bbq_monitor.ico'} ({', '.join(str(s) for s in SIZES)} px)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
