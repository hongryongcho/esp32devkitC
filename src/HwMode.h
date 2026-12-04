// I/O board detection and hardware mode (replaces the MCU_ONLY build flag).
//
// Devices on the I/O board: TCA9534 0x20 (FET) / 0x21 (IO, board ID) / 0x22 (Relay),
// ADS1015 0x48 / 0x49, DAC7678 0x4C (I2C, SDA=19 SCL=18) and MAX31856 (SPI).
//
// Mode (decided at boot, see hwBootDetect):
//   REAL  : all devices answer -> I/O board used.
//   NOHW  : no I2C device answers (bare ESP32) -> hardware skipped, board ID 0, CAN off.
//   FAULT : some devices missing -> hardware used where present, process start (run) blocked.
//   SIM   : setting "sim" -> I/O board not used even if present (DAC is still set to its safe value).
// Setting (NVS "hw"/"mode"): auto (default) | real (missing devices = FAULT, never NOHW) | sim.
// hw.attach (JSON protocol) re-probes at runtime and switches NOHW/SIM/FAULT -> REAL.
#pragma once

#include <Arduino.h>
#include <ArduinoJson.h>

enum class HwMode : uint8_t { Real = 0, NoHw = 1, Fault = 2, Sim = 3 };
enum class HwSetting : uint8_t { Auto = 0, Real = 1, Sim = 2 };

struct HwDevices {
  bool tcaFet = false;     // 0x20
  bool tcaIo = false;      // 0x21 (board ID)
  bool tcaRelay = false;   // 0x22
  bool ads48 = false;
  bool ads49 = false;
  bool dac = false;        // 0x4C
  bool max31856 = false;   // SPI (checked only when the I/O board is used)
  int i2cCount() const { return tcaFet + tcaIo + tcaRelay + ads48 + ads49 + dac; }
};

extern HwMode g_hwMode;
extern HwSetting g_hwSetting;
extern HwDevices g_hwDev;

// I/O board drivers run (100 ms hardware loop, TC reads, outputs)
inline bool hwActive() { return g_hwMode == HwMode::Real || g_hwMode == HwMode::Fault; }

const char* hwModeName();
const char* hwSettingName();

void hwBootDetect();       // setup(), right after Wire.begin(): probe I2C, DAC safe value, decide mode
void hwBootInitDevices();  // setup(): I/O expanders (PCF8574) + board ID log
void hwBootInitSensors();  // setup(): ADS1015 + MAX31856, final mode, summary line

// Runtime switch to REAL. Returns nullptr on success, else an error code:
// "BUSY" (process running), "HW_INCOMPLETE" (devices missing), "REBOOT_REQUIRED" (board ID != 0).
const char* hwAttach();
bool hwSetSetting(const char* name);   // saves to NVS; applies at next boot

// Process start is blocked in FAULT (run targets other than 0 START_INIT, 2 IDLE, 7 RESET).
bool hwRunAllowed(const char* line);

void hwFillJson(JsonObject o);
