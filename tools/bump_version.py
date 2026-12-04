"""Bump the firmware version in src/Version.h.

    python tools/bump_version.py patch    # every release          2.1.0 -> 2.1.1
    python tools/bump_version.py minor    # function added/changed 2.1.3 -> 2.2.0
    python tools/bump_version.py major    # important change       2.2.1 -> 3.0.0
    python tools/bump_version.py          # show the current version
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HEADER = Path(__file__).resolve().parent.parent / "src" / "Version.h"
PARTS = ("MAJOR", "MINOR", "PATCH")


def read(text: str) -> list[int]:
    return [int(re.search(rf"#define FW_VERSION_{p} (\d+)", text).group(1)) for p in PARTS]


def main() -> int:
    text = HEADER.read_bytes().decode("utf-8")
    ver = read(text)
    if len(sys.argv) < 2:
        print(".".join(map(str, ver)))
        return 0
    kind = sys.argv[1].lower()
    if kind not in ("major", "minor", "patch"):
        print(__doc__)
        return 2
    i = ("major", "minor", "patch").index(kind)
    new = ver[:i] + [ver[i] + 1] + [0] * (2 - i)
    for p, v in zip(PARTS, new):
        text = re.sub(rf"(#define FW_VERSION_{p} )\d+", rf"\g<1>{v}", text)
    HEADER.write_bytes(text.encode("utf-8"))
    print(f"{'.'.join(map(str, ver))} -> {'.'.join(map(str, new))}  ({HEADER.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
