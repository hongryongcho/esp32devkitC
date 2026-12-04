#include "HwMode.h"

#include <Preferences.h>
#include <Wire.h>

#include "ADS1015Manager.h"
#include "Console.h"
#include "DAC7678Manager.h"
#include "IOExpander.h"
#include "batagota.h"
#include "main.h"

// BOPDrv .ino
bool initThermoCoupleSystem();
extern Batagota batagota;

HwMode g_hwMode = HwMode::NoHw;
HwSetting g_hwSetting = HwSetting::Auto;
HwDevices g_hwDev;

namespace {
constexpr const char* kPrefNs = "hw";
constexpr const char* kPrefMode = "mode";
bool g_dacInitDone = false;
bool g_expandersDone = false;
bool g_sensorsDone = false;

bool i2cPresent(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

void probeI2C() {
  g_hwDev.tcaFet = i2cPresent(0x20);
  g_hwDev.tcaIo = i2cPresent(0x21);
  g_hwDev.tcaRelay = i2cPresent(0x22);
  g_hwDev.ads48 = i2cPresent(0x48);
  g_hwDev.ads49 = i2cPresent(0x49);
  g_hwDev.dac = i2cPresent(0x4C);
}

void initDacSafe() {
  // Write the safe (0) target right away so a connected motor is not driven at boot.
  if (g_hwDev.dac && !g_dacInitDone) {
    dac7678Manager.init();
    g_dacInitDone = true;
  }
}

void initExpanders() {
  if (g_expandersDone) return;
  if (g_hwDev.tcaFet) ioEx_FET.begin(Wire);       // outputs forced to 0
  if (g_hwDev.tcaIo) ioEx_IO.begin(Wire);
  if (g_hwDev.tcaRelay) ioEx_Relay.begin(Wire);   // outputs forced to 0
  ioBoard.loop_cnt = 0;
  g_expandersDone = true;
}

void initSensors() {
  if (g_sensorsDone) return;
  if (g_hwDev.ads48 || g_hwDev.ads49) {
    ads1015Manager.init();
  }
  g_hwDev.max31856 = initThermoCoupleSystem();
  g_sensorsDone = true;
}

bool allPresent() { return g_hwDev.i2cCount() == 6 && g_hwDev.max31856; }

void printSummary(const char* when) {
  Console.printf("[HW] %s: mode=%s setting=%s  TCA 0x20=%d 0x21=%d 0x22=%d  ADS 0x48=%d 0x49=%d  DAC=%d  MAX31856=%d\n",
                 when, hwModeName(), hwSettingName(), g_hwDev.tcaFet, g_hwDev.tcaIo, g_hwDev.tcaRelay,
                 g_hwDev.ads48, g_hwDev.ads49, g_hwDev.dac, g_hwDev.max31856);
  if (g_hwMode == HwMode::Fault) {
    Console.println("[HW] FAULT: I/O board devices missing -> process start blocked (check I2C/SPI wiring)");
  } else if (g_hwMode == HwMode::NoHw) {
    Console.println("[HW] no I/O board: hardware skipped (simulation). Send hw.attach after connecting it.");
  }
}

}  // namespace

const char* hwModeName() {
  switch (g_hwMode) {
    case HwMode::Real: return "real";
    case HwMode::Fault: return "fault";
    case HwMode::Sim: return "sim";
    default: return "nohw";
  }
}

const char* hwSettingName() {
  switch (g_hwSetting) {
    case HwSetting::Real: return "real";
    case HwSetting::Sim: return "sim";
    default: return "auto";
  }
}

void hwBootDetect() {
  Preferences p;
  if (p.begin(kPrefNs, true)) {
    uint8_t s = p.getUChar(kPrefMode, 0);
    p.end();
    g_hwSetting = s <= 2 ? (HwSetting)s : HwSetting::Auto;
  }
  probeI2C();
  initDacSafe();   // safety: also in SIM when a DAC is present
  const int n = g_hwDev.i2cCount();
  if (g_hwSetting == HwSetting::Sim) {
    g_hwMode = HwMode::Sim;
  } else if (n == 6) {
    g_hwMode = HwMode::Real;                 // MAX31856 checked in hwBootInitSensors
  } else if (n == 0 && g_hwSetting == HwSetting::Auto) {
    g_hwMode = HwMode::NoHw;
  } else {
    g_hwMode = HwMode::Fault;
  }
  Console.printf("[HW] boot probe: %d/6 I2C devices, setting=%s -> %s\n", n, hwSettingName(), hwModeName());
}

void hwBootInitDevices() {
  if (!hwActive()) {
    rSys.hw_bd_id_num = 0;     // no I/O board: MASTER
    return;
  }
  initExpanders();
  // Board ID straps on 0x21 P0-P3. With the old TCA9534-style access the read always returned 0
  // (the register byte 0x00 was written to the pins first), so every board ran as MASTER. Until the
  // straps are confirmed the board stays MASTER (WiFi/MQTT); the real strap value is only logged.
  if (g_hwDev.tcaIo) {
    Console.printf("[HW] board ID straps (0x21 P0-P3) = %d (not applied: MASTER kept)\n", Get_Board_ID_Number());
  }
  rSys.hw_bd_id_num = 0;
}


void hwBootInitSensors() {
  if (hwActive()) {
    initSensors();
    if (g_hwMode == HwMode::Real && !allPresent()) {
      g_hwMode = HwMode::Fault;
    }
  }
  printSummary("boot");
}

const char* hwAttach() {
  if (g_hwMode == HwMode::Real) return nullptr;
  if ((batagota.getCurrentState() / 1000) * 1000 != 1000) {
    return "BUSY";               // outputs would jump to the running process's values
  }
  probeI2C();
  if (g_hwDev.i2cCount() != 6) {
    printSummary("attach");
    return "HW_INCOMPLETE";
  }
  initDacSafe();
  initExpanders();
  const int id = 0;   // board ID straps not applied yet (see hwBootInitDevices)
  if (id != 0) {
    Console.printf("[HW] attach: board ID %d (CAN SLAVE) -> reboot required\n", id);
    return "REBOOT_REQUIRED";
  }
  rSys.hw_bd_id_num = 0;
  initSensors();
  g_hwMode = allPresent() ? HwMode::Real : HwMode::Fault;
  printSummary("attach");
  return g_hwMode == HwMode::Real ? nullptr : "HW_INCOMPLETE";
}

bool hwSetSetting(const char* name) {
  HwSetting s;
  if (strcmp(name, "auto") == 0) s = HwSetting::Auto;
  else if (strcmp(name, "real") == 0) s = HwSetting::Real;
  else if (strcmp(name, "sim") == 0) s = HwSetting::Sim;
  else return false;
  Preferences p;
  if (!p.begin(kPrefNs, false)) return false;
  p.putUChar(kPrefMode, (uint8_t)s);
  p.end();
  g_hwSetting = s;
  return true;
}

bool hwRunAllowed(const char* line) {
  if (g_hwMode != HwMode::Fault) return true;
  if (strncasecmp(line, "ba+run=", 7) != 0) return true;
  const int target = atoi(line + 7);
  if (target == 0 || target == 2 || target == 7) return true;   // START_INIT / IDLE / RESET
  Console.printf("[HW] run blocked: I/O board fault (%s)\n", line);
  return false;
}

void hwFillJson(JsonObject o) {
  o["mode"] = hwModeName();
  o["setting"] = hwSettingName();
  o["board_id"] = rSys.hw_bd_id_num;
  JsonObject d = o["devices"].to<JsonObject>();
  d["tca_fet"] = g_hwDev.tcaFet;
  d["tca_io"] = g_hwDev.tcaIo;
  d["tca_relay"] = g_hwDev.tcaRelay;
  d["ads_48"] = g_hwDev.ads48;
  d["ads_49"] = g_hwDev.ads49;
  d["dac"] = g_hwDev.dac;
  d["max31856"] = g_hwDev.max31856;
}
