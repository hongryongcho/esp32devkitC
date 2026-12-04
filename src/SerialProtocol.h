// Serial JSON Lines protocol (subset of SIMULATION_DESIGN.md §7-§8).
//
// Implemented message types (Serial only for now):
//   PC -> board : hello, ping, stream, manual, cfg.rate.get, cfg.rate.set, cfg.net.get, cfg.net.set,
//                 hw.get, hw.attach, hw.set, sys.reboot
//   board -> PC : <req>.r responses, periodic "in" (inputs) and "out" (outputs/state)
//
// A line is a protocol message only if it is a JSON object with "v" and "t".
// The legacy debug status JSON (Batagota::printDebugJSON) is unchanged and can be
// switched with stream {"status":true|false}.
#pragma once

#include <Arduino.h>

namespace SerialProto {

static constexpr uint8_t  kVersion     = 1;
static constexpr uint32_t kInMsDefault  = 333;
static constexpr uint32_t kOutMsDefault = 1000;
static constexpr uint32_t kInMsMin      = 100;
static constexpr uint32_t kOutMsMin     = 200;
static constexpr uint32_t kRateMsMax    = 60000;
static constexpr uint32_t kManualLeaseSDefault = 300;  // "manual" hold lease (s): 5 min, PC refreshes every 3 min
static constexpr uint32_t kManualLeaseSMax     = 300;

// Load saved rates from NVS. Streams start disabled; the PC enables them with "stream".
void begin(const char* fwVersion, const char* buildTime, uint32_t baud);

// Handle one received line that starts with '{'. Always consumes the line.
void handleLine(const String& line);

// Emit due "in"/"out" messages. Call every loop iteration.
void loop(uint32_t nowMs);

// Why the chip last restarted (esp_reset_reason): "POWERON", "BROWNOUT", "PANIC", ...
// Sent in hello.r "reset" so the monitor can tell why the board rebooted.
const char* resetReasonName();

}  // namespace SerialProto
