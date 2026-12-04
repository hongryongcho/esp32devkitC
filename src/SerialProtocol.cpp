#include "Console.h"
#include "SerialProtocol.h"

#include <ArduinoJson.h>
#include <Preferences.h>

#include <WiFi.h>
#include <esp_system.h>

#include "ConfigManager.h"
#include "IOBoard.h"
#include "IOExpander.h"
#include <Wire.h>
#include "MQTTService.h"
#include "HwMode.h"
#include "batagota.h"

extern Batagota batagota;
extern int relayStatus[8];
extern bool g_mqttLogEnabled;               // BOPDrv .ino
void setMqttLogEnable(bool enabled, const char* reason, bool persist);

namespace SerialProto {
namespace {

constexpr const char* kPrefNs     = "proto";
constexpr const char* kPrefInMs   = "in_ms";
constexpr const char* kPrefOutMs  = "out_ms";

const char* g_fw    = "";
const char* g_build = "";
uint32_t g_baud     = 0;

uint32_t g_inMs  = kInMsDefault;
uint32_t g_outMs = kOutMsDefault;
bool g_inOn  = false;
bool g_outOn = false;
uint32_t g_inSeq  = 0;
uint32_t g_outSeq = 0;
uint32_t g_lastInMs  = 0;
uint32_t g_lastOutMs = 0;

// One output line buffer shared by in/out (loop is single-threaded).
char g_buf[512];

uint8_t mask8(const int* v, uint8_t n) {
  uint8_t m = 0;
  for (uint8_t i = 0; i < n; i++) {
    if (v[i]) m |= (uint8_t)(1u << i);
  }
  return m;
}

int32_t x10(float v) { return (int32_t)lroundf(v * 10.0f); }

// Append printf-style text to g_buf at *pos, clamped to the buffer size.
void put(size_t* pos, const char* fmt, ...) {
  if (*pos >= sizeof(g_buf)) return;
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(g_buf + *pos, sizeof(g_buf) - *pos, fmt, ap);
  va_end(ap);
  if (n > 0) *pos += (size_t)n;
}

void emitLine(size_t len) {
  if (len >= sizeof(g_buf)) return;  // truncated: drop rather than send broken JSON
  Console.write((const uint8_t*)g_buf, len);
  Console.write('\n');
}

void sendIn(uint32_t now) {
  size_t p = 0;
  put(&p, "{\"v\":%u,\"t\":\"in\",\"s\":%lu,\"ts\":%lu,\"d\":{\"tc\":[",
      kVersion, (unsigned long)g_inSeq++, (unsigned long)now);
  for (int i = 0; i < 4; i++) put(&p, i ? ",%ld" : "%ld", (long)x10(ioBoard.TC[i]));
  put(&p, "],\"ea\":[");
  for (int i = 0; i < 8; i++) put(&p, i ? ",%ld" : "%ld", (long)lroundf(ioBoard.ads1015_adc[i] * 1000.0f));
  put(&p, "],\"it\":[");
  for (int i = 0; i < 6; i++) put(&p, i ? ",%ld" : "%ld", (long)x10(ioBoard.temperature[i]));
  put(&p, "],\"gi\":%u,\"fq\":[%ld,%ld]}}",
      mask8(ioBoard.gpi, 2), (long)lroundf(ioBoard.freq[0]), (long)lroundf(ioBoard.freq[1]));
  emitLine(p);
}

void sendOut(uint32_t now) {
  size_t p = 0;
  put(&p, "{\"v\":%u,\"t\":\"out\",\"s\":%lu,\"ts\":%lu,\"d\":{\"st\":%u,\"ig\":\"%s\",\"err\":%lu,"
          "\"rl\":%u,\"fe\":%u,\"ld\":%u,\"go\":%u,\"pw\":[%d,%d],\"dx\":[",
      kVersion, (unsigned long)g_outSeq++, (unsigned long)now,
      batagota.getCurrentState(), batagota.getIgnitorStateName(),
      (unsigned long)batagota.getLastErrorCode(),
      mask8(relayStatus, 8), mask8(ioBoard.fet, 8), mask8(ioBoard.led, 4), mask8(ioBoard.gpo, 2),
      ioBoard.pwm[0], ioBoard.pwm[1]);
  for (int i = 0; i < 8; i++) put(&p, i ? ",%d" : "%d", ioBoard.dac7678_target[i]);
  put(&p, "],\"di\":[%.2f,%.2f],\"mh\":%u}}", ioBoard.dac[0], ioBoard.dac[1],
      batagota.isManualOutputHoldEffective() ? 1u : 0u);
  emitLine(p);
}

void saveRates() {
  Preferences prefs;
  if (!prefs.begin(kPrefNs, false)) return;
  prefs.putUInt(kPrefInMs, g_inMs);
  prefs.putUInt(kPrefOutMs, g_outMs);
  prefs.end();
}

// Send a response envelope. `d` is filled by the caller; "ok" is added here.
void respond(const char* reqType, JsonVariantConst id, bool ok, const char* err, JsonDocument& d) {
  JsonDocument doc;
  doc["v"] = kVersion;
  String t = String(reqType) + ".r";
  doc["t"] = t;
  if (!id.isNull()) doc["id"] = id;
  doc["ts"] = millis();
  d["ok"] = ok;
  if (!ok && err) d["err"] = err;
  doc["d"] = d;
  serializeJson(doc, Console);
  Console.write('\n');
}

void fillRates(JsonDocument& d) {
  d["in_ms"] = g_inMs;
  d["out_ms"] = g_outMs;
}

void fillStreams(JsonDocument& d) {
  d["in"] = g_inOn;
  d["out"] = g_outOn;
  d["status"] = batagota.isDebugJsonPrintEnabled();
}

// ---- network config (WiFiConfig in ConfigManager.h) ----------------------------
// String fields: JSON key <-> WiFiConfig member. Values longer than the member are rejected.
struct NetStr {
  const char* key;
  size_t off;
  size_t size;
};
const NetStr kNetStr[] = {
    {"ssid", offsetof(WiFiConfig, ssid), sizeof(WiFiConfig::ssid)},
    {"wifi_pass", offsetof(WiFiConfig, password), sizeof(WiFiConfig::password)},
    {"mqtt_server", offsetof(WiFiConfig, mqttServer), sizeof(WiFiConfig::mqttServer)},
    {"mqtt_user", offsetof(WiFiConfig, mqttId), sizeof(WiFiConfig::mqttId)},
    {"mqtt_pass", offsetof(WiFiConfig, mqttPass), sizeof(WiFiConfig::mqttPass)},
    {"mqtt_client_id", offsetof(WiFiConfig, mqttClientId), sizeof(WiFiConfig::mqttClientId)},
    {"sub_topic", offsetof(WiFiConfig, mqttSubTopic), sizeof(WiFiConfig::mqttSubTopic)},
    {"cmd_topic", offsetof(WiFiConfig, mqttCMDTopic), sizeof(WiFiConfig::mqttCMDTopic)},
    {"pub_topic", offsetof(WiFiConfig, mqttPubTopic), sizeof(WiFiConfig::mqttPubTopic)},
    {"mqtt_path", offsetof(WiFiConfig, mqttPath), sizeof(WiFiConfig::mqttPath)},
};

// mqtt_transport <-> MqttTransport, mqtt_version <-> protocol level
const char* const kTransportNames[] = {"", "tcp", "tls", "ws", "wss"};

const char* transportName(uint8_t t) {
  return (t >= MQTT_TRANSPORT_TCP && t <= MQTT_TRANSPORT_WSS) ? kTransportNames[t] : "tcp";
}

int transportFromName(const char* s) {
  for (int i = MQTT_TRANSPORT_TCP; i <= MQTT_TRANSPORT_WSS; i++) {
    if (strcmp(s, kTransportNames[i]) == 0) return i;
  }
  return -1;
}

const char* versionName(uint8_t v) { return v == MQTT_PROTO_LEVEL_3_1 ? "3.1" : "3.1.1"; }

char* netField(WiFiConfig& c, const NetStr& f) { return reinterpret_cast<char*>(&c) + f.off; }

void fillNet(JsonDocument& d) {
  WiFiConfig& c = configManager.getConfig();
  for (const NetStr& f : kNetStr) {
    char tmp[65];
    size_t n = strnlen(netField(c, f), f.size);
    memcpy(tmp, netField(c, f), n);
    tmp[n] = '\0';
    d[f.key] = tmp;
  }
  char mode[2] = {isprint((unsigned char)c.mqttlogMode) ? c.mqttlogMode : '?', '\0'};
  d["mqtt_mode"] = mode;
  d["mqtt_dev_no"] = c.mqttlogNumber;
  d["mqtt_port"] = c.mqttPort;
  d["mqtt_transport"] = transportName(c.mqttTransport);
  d["mqtt_version"] = versionName(c.mqttVersion);
  d["mqtt_enabled"] = g_mqttLogEnabled;
  d["wifi_connected"] = WiFi.status() == WL_CONNECTED;
  d["ip"] = WiFi.localIP().toString();
  d["rssi"] = WiFi.status() == WL_CONNECTED ? WiFi.RSSI() : 0;
  d["mqtt_connected"] = mqttService.isConnected();
  JsonObject def = d["mqtt_defaults"].to<JsonObject>();   // factory values (ConfigManager.h)
  def["mqtt_server"] = DEFAULT_MQTT_HOST;
  def["mqtt_transport"] = transportName(DEFAULT_MQTT_TRANSPORT);
  def["mqtt_port"] = DEFAULT_MQTT_PORT;
  def["mqtt_path"] = DEFAULT_MQTT_PATH;
  def["mqtt_version"] = versionName(DEFAULT_MQTT_VERSION);
  def["mqtt_user"] = "";
  def["mqtt_pass"] = "";
}

// Validate everything first, then apply, so a bad field leaves the config untouched.
const char* applyNet(JsonVariantConst in, const char** badKey) {
  WiFiConfig next = configManager.getConfig();
  for (const NetStr& f : kNetStr) {
    if (in[f.key].isNull()) continue;
    if (!in[f.key].is<const char*>()) { *badKey = f.key; return "BAD_ARG"; }
    const char* s = in[f.key].as<const char*>();
    if (strlen(s) >= f.size) { *badKey = f.key; return "TOO_LONG"; }
    memset(netField(next, f), 0, f.size);
    memcpy(netField(next, f), s, strlen(s));
  }
  if (!in["mqtt_mode"].isNull()) {
    const char* m = in["mqtt_mode"] | "";
    if (strlen(m) != 1 || !isalnum((unsigned char)m[0])) { *badKey = "mqtt_mode"; return "BAD_ARG"; }
    next.mqttlogMode = m[0];
  }
  if (!in["mqtt_dev_no"].isNull()) {
    int n = in["mqtt_dev_no"] | -1;
    if (n < 0 || n > 999) { *badKey = "mqtt_dev_no"; return "BAD_ARG"; }
    next.mqttlogNumber = n;
  }
  if (!in["mqtt_port"].isNull()) {
    int p = in["mqtt_port"] | 0;
    if (p < 1 || p > 65535) { *badKey = "mqtt_port"; return "BAD_ARG"; }
    next.mqttPort = p;
  }
  if (!in["mqtt_transport"].isNull()) {
    int t = transportFromName(in["mqtt_transport"] | "");
    if (t < 0) { *badKey = "mqtt_transport"; return "BAD_ARG"; }
    next.mqttTransport = (uint8_t)t;
  }
  if (!in["mqtt_version"].isNull()) {
    const char* v = in["mqtt_version"] | "";
    if (strcmp(v, "3.1") == 0) next.mqttVersion = MQTT_PROTO_LEVEL_3_1;
    else if (strcmp(v, "3.1.1") == 0) next.mqttVersion = MQTT_PROTO_LEVEL_3_1_1;
    else { *badKey = "mqtt_version"; return "BAD_ARG"; }
  }
  if (next.mqttPath[0] != '\0' && next.mqttPath[0] != '/') { *badKey = "mqtt_path"; return "BAD_ARG"; }
  if (in["mqtt_defaults"] | false) {
    // Factory broker settings; explicit keys in the same request are ignored for these fields.
    WiFiConfig saved = configManager.getConfig();
    configManager.getConfig() = next;
    configManager.applyMqttDefaults();
    next = configManager.getConfig();
    configManager.getConfig() = saved;
  }
  // Same derivation as the AP portal (WiFiManager.cpp handleSave).
  if (in["auto_topics"] | false) {
    snprintf(next.mqttSubTopic, sizeof(next.mqttSubTopic), "BAGO/%c%d/Log", next.mqttlogMode, next.mqttlogNumber);
    snprintf(next.mqttCMDTopic, sizeof(next.mqttCMDTopic), "BAGO/%c%d/Cmd", next.mqttlogMode, next.mqttlogNumber);
    snprintf(next.mqttPubTopic, sizeof(next.mqttPubTopic), "BAGO/%c%d/Status", next.mqttlogMode, next.mqttlogNumber);
  }
  configManager.getConfig() = next;
  configManager.save();
  if (!in["mqtt_enabled"].isNull()) {
    setMqttLogEnable(in["mqtt_enabled"].as<bool>(), "SERIAL_PROTO", true);
  }
  return nullptr;
}

void rebootSoon() {
  Console.pump();     // MQTT mode: publish the reply before restarting
  delay(300);
  Serial.flush();
  delay(200);
  ESP.restart();
}

}  // namespace

const char* resetReasonName() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:   return "POWERON";
    case ESP_RST_EXT:       return "EXT";
    case ESP_RST_SW:        return "SW";
    case ESP_RST_PANIC:     return "PANIC";
    case ESP_RST_INT_WDT:   return "INT_WDT";
    case ESP_RST_TASK_WDT:  return "TASK_WDT";
    case ESP_RST_WDT:       return "WDT";
    case ESP_RST_DEEPSLEEP: return "DEEPSLEEP";
    case ESP_RST_BROWNOUT:  return "BROWNOUT";
    case ESP_RST_SDIO:      return "SDIO";
    default:                return "UNKNOWN";
  }
}

void begin(const char* fwVersion, const char* buildTime, uint32_t baud) {
  g_fw = fwVersion;
  g_build = buildTime;
  g_baud = baud;
  Preferences prefs;
  if (prefs.begin(kPrefNs, true)) {
    uint32_t inMs = prefs.getUInt(kPrefInMs, kInMsDefault);
    uint32_t outMs = prefs.getUInt(kPrefOutMs, kOutMsDefault);
    prefs.end();
    if (inMs >= kInMsMin && inMs <= kRateMsMax) g_inMs = inMs;
    if (outMs >= kOutMsMin && outMs <= kRateMsMax) g_outMs = outMs;
  }
}

void handleLine(const String& line) {
  JsonDocument req;
  JsonDocument d;
  if (deserializeJson(req, line) != DeserializationError::Ok || !req.is<JsonObject>()) {
    respond("error", JsonVariantConst(), false, "BAD_JSON", d);
    return;
  }
  const char* t = req["t"] | "";
  JsonVariantConst id = req["id"];
  JsonVariantConst in = req["d"];
  if (t[0] == '\0' || req["v"].isNull()) {
    respond("error", id, false, "BAD_JSON", d);
    return;
  }
  if ((req["v"] | 0) != kVersion) {
    respond(t, id, false, "BAD_VERSION", d);
    return;
  }

  if (strcmp(t, "hello") == 0) {
    d["proto"] = kVersion;
    d["fw"] = g_fw;
    d["build"] = g_build;
    d["baud"] = g_baud;
    d["reset"] = resetReasonName();
    d["mcu_only"] = !hwActive();          // kept for older monitors: true = no I/O board in use
    hwFillJson(d["hw"].to<JsonObject>());
    fillRates(d);
    fillStreams(d);
    JsonObject con = d["console"].to<JsonObject>();   // where board output goes (Console.h)
    con["mode"] = Console.modeName();
    con["mqtt_connected"] = mqttService.isConnected();
    con["base"] = consoleBaseTopic();
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "ping") == 0) {
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "stream") == 0) {
    if (!in["in"].isNull()) g_inOn = in["in"].as<bool>();
    if (!in["out"].isNull()) g_outOn = in["out"].as<bool>();
    if (!in["status"].isNull()) batagota.setDebugJsonPrintEnabled(in["status"].as<bool>());
    // Send first sample right away instead of waiting a full period.
    g_lastInMs = millis() - g_inMs;
    g_lastOutMs = millis() - g_outMs;
    fillStreams(d);
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "manual") == 0) {
    // {"hold":true|false, "lease_s":30}: manual output hold in IDLE_WAIT (Batagota::setManualOutputHold)
    if (!in["hold"].isNull()) {
      uint32_t leaseS = in["lease_s"] | kManualLeaseSDefault;
      if (leaseS < 5) leaseS = 5;
      if (leaseS > kManualLeaseSMax) leaseS = kManualLeaseSMax;
      batagota.setManualOutputHold(in["hold"].as<bool>(), leaseS * 1000UL);
    }
    d["hold"] = batagota.isManualOutputHold();
    d["active"] = batagota.isManualOutputHoldEffective();     // hold applies now (IDLE_WAIT)
    d["remain_ms"] = batagota.manualOutputHoldRemainMs();
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "cfg.rate.get") == 0) {
    fillRates(d);
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "cfg.rate.set") == 0) {
    uint32_t inMs = in["in_ms"].isNull() ? g_inMs : in["in_ms"].as<uint32_t>();
    uint32_t outMs = in["out_ms"].isNull() ? g_outMs : in["out_ms"].as<uint32_t>();
    if (inMs < kInMsMin || inMs > kRateMsMax || outMs < kOutMsMin || outMs > kRateMsMax) {
      fillRates(d);
      respond(t, id, false, "BAD_ARG", d);
      return;
    }
    g_inMs = inMs;
    g_outMs = outMs;
    bool saved = in["save"] | false;
    if (saved) saveRates();
    fillRates(d);
    d["saved"] = saved;
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "cfg.net.get") == 0) {
    fillNet(d);
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "cfg.net.set") == 0) {
    const char* badKey = nullptr;
    const char* err = applyNet(in, &badKey);
    if (err) {
      d["field"] = badKey;
      fillNet(d);
      respond(t, id, false, err, d);
      return;
    }
    bool reboot = in["reboot"] | false;
    fillNet(d);
    d["saved"] = true;
    d["reboot"] = reboot;
    respond(t, id, true, nullptr, d);
    if (reboot) rebootSoon();   // WiFi/MQTT settings take effect at boot
  } else if (strcmp(t, "run.skip") == 0) {
    // Test aid: end the current waiting stage as if its condition were met (no heaters fitted).
    uint16_t from = 0, to = 0;
    const char* err = batagota.skipCurrentStage(from, to);
    d["from"] = from;
    if (!err) d["to"] = to;
    respond(t, id, err == nullptr, err, d);
  } else if (strcmp(t, "hw.get") == 0) {
    hwFillJson(d.to<JsonObject>());
    respond(t, id, true, nullptr, d);
  } else if (strcmp(t, "hw.attach") == 0) {
    const char* err = hwAttach();
    hwFillJson(d.to<JsonObject>());
    respond(t, id, err == nullptr, err, d);
  } else if (strcmp(t, "hw.set") == 0) {
    const char* setting = in["setting"] | "";
    bool ok = hwSetSetting(setting);
    hwFillJson(d.to<JsonObject>());
    d["applies"] = "next_boot";
    respond(t, id, ok, ok ? nullptr : "BAD_ARG", d);
  } else if (strcmp(t, "sys.reboot") == 0) {
    respond(t, id, true, nullptr, d);
    rebootSoon();
  } else {
    respond(t, id, false, "UNKNOWN_TYPE", d);
  }
}

void loop(uint32_t nowMs) {
  if (g_inOn && nowMs - g_lastInMs >= g_inMs) {
    g_lastInMs = nowMs;
    sendIn(nowMs);
  }
  if (g_outOn && nowMs - g_lastOutMs >= g_outMs) {
    g_lastOutMs = nowMs;
    sendOut(nowMs);
  }
}

}  // namespace SerialProto
