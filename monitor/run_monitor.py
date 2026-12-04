"""BATAGOTA monitor entry point.

    python run_monitor.py                      # choose Serial port or MQTT device in the UI
    python run_monitor.py --port COM3 --connect
    python run_monitor.py --mqtt M2 --connect  # no cable: board M2 over the broker (MQTT tab settings)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6 import QtGui, QtWidgets

from ui import theme
from ui.main_window import MainWindow

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser(description="BATAGOTA serial / MQTT monitor")
    ap.add_argument("--port", default="", help="serial port, e.g. COM3")
    ap.add_argument("--baud", type=int, default=921600, help="baud rate (firmware default 921600)")
    ap.add_argument("--mqtt", default="", metavar="DEVICE",
                    help="connect over MQTT to this device (M2, M3, ...) instead of Serial")
    ap.add_argument("--connect", action="store_true", help="connect on start")
    ap.add_argument("--log-dir", default=str(HERE / "logs"), help="SQLite log folder")
    ap.add_argument("--log-keep-days", type=int, default=31,
                    help="delete logs older than this many days (0: keep everything)")
    args = ap.parse_args()

    if sys.platform == "win32":
        # own taskbar entry/icon instead of python.exe's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BATAGOTA.Monitor")
    app = QtWidgets.QApplication(sys.argv)
    app.setWindowIcon(QtGui.QIcon(str(HERE / "assets" / "bbq_monitor.ico")))
    theme.apply(app)
    via = "mqtt" if args.mqtt else ("serial" if args.port else "")
    win = MainWindow(Path(args.log_dir), port=args.port, baud=args.baud, via=via, device=args.mqtt,
                     log_keep_days=args.log_keep_days)
    win.show()
    if args.connect and args.mqtt:
        win.connect_mqtt()
    elif args.connect and args.port:
        win.connect_port()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
