// Firmware version: MAJOR.MINOR.PATCH (reported as "fw" in hello.r, printed at boot).
//
//   MAJOR : important / incompatible change (protocol or behaviour the monitor/HMI must follow).
//           Resets MINOR and PATCH to 0.
//   MINOR : a function was added or changed. Resets PATCH to 0.
//   PATCH : every release (fixes, small changes).
//
// Bump with:  python tools/bump_version.py patch|minor|major
// The monitor (monitor/core/fw_version.py) asks for an update when the board is older than
// the version it needs.
#pragma once

#define FW_VERSION_MAJOR 2
#define FW_VERSION_MINOR 2
#define FW_VERSION_PATCH 0

#define FW_VERSION_STR_(a, b, c) #a "." #b "." #c
#define FW_VERSION_STR(a, b, c) FW_VERSION_STR_(a, b, c)
#define FIRMWARE_VERSION FW_VERSION_STR(FW_VERSION_MAJOR, FW_VERSION_MINOR, FW_VERSION_PATCH)
