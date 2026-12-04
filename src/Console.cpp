#include "Console.h"

#include <deque>

#include "ConfigManager.h"
#include "MQTTService.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

ConsoleOut Console;

namespace {
constexpr size_t kMaxQueuedLines = 64;
constexpr size_t kMaxQueuedBytes = 16 * 1024;
constexpr int kMaxPublishPerPump = 24;

std::deque<String> g_lines;     // complete lines waiting for pump() (guarded by mutex_)
size_t g_queuedBytes = 0;
}  // namespace

String consoleBaseTopic() {
  const WiFiConfig& c = configManager.getConfig();
  char buf[24];
  snprintf(buf, sizeof(buf), "BAGO/%c%d", isprint((unsigned char)c.mqttlogMode) ? c.mqttlogMode : 'M',
           c.mqttlogNumber);
  return String(buf);
}
String consoleInTopic() { return consoleBaseTopic() + "/Console/In"; }
String consoleOutTopic() { return consoleBaseTopic() + "/Console/Out"; }

void ConsoleOut::begin() {
  if (!mutex_) {
    mutex_ = xSemaphoreCreateRecursiveMutex();
  }
}

bool ConsoleOut::lock() {
  return mutex_ && xSemaphoreTakeRecursive((SemaphoreHandle_t)mutex_, portMAX_DELAY) == pdTRUE;
}

void ConsoleOut::unlock() { xSemaphoreGiveRecursive((SemaphoreHandle_t)mutex_); }

size_t ConsoleOut::write(uint8_t c) { return write(&c, 1); }

size_t ConsoleOut::write(const uint8_t* buf, size_t size) {
  // SERIAL mode, before begin(), or pump()'s own logging: straight to Serial.
  if (mode_ != Mode::Mqtt || !mutex_ ||
      (pumpTask_ && pumpTask_ == (void*)xTaskGetCurrentTaskHandle())) {
    return Serial.write(buf, size);
  }
  if (!lock()) {
    return Serial.write(buf, size);
  }
  for (size_t i = 0; i < size; i++) {
    const char ch = (char)buf[i];
    if (ch == '\r') continue;
    if (ch == '\n') {
      endLine();
      continue;
    }
    if (lineLen_ >= sizeof(line_) - 1) endLine();   // over-long line: split
    line_[lineLen_++] = ch;
  }
  unlock();
  return size;
}

void ConsoleOut::flush() {
  if (mode_ == Mode::Serial) Serial.flush();
}

void ConsoleOut::endLine() {
  if (lineLen_ == 0) return;
  line_[lineLen_] = '\0';
  while (!g_lines.empty() && (g_lines.size() >= kMaxQueuedLines || g_queuedBytes + lineLen_ > kMaxQueuedBytes)) {
    g_queuedBytes -= g_lines.front().length();
    g_lines.pop_front();
    dropped_++;
  }
  g_lines.emplace_back(line_);
  g_queuedBytes += lineLen_;
  lineLen_ = 0;
}

void ConsoleOut::setMode(Mode m, const char* reason) {
  if (m == mode_) return;
  if (lock()) {
    if (m == Mode::Serial) {   // anything still queued would never be published
      g_lines.clear();
      g_queuedBytes = 0;
      lineLen_ = 0;
    }
    mode_ = m;
    unlock();
  } else {
    mode_ = m;
  }
  char note[192];
  snprintf(note, sizeof(note),
           "{\"v\":1,\"t\":\"console\",\"ts\":%lu,\"d\":{\"mode\":\"%s\",\"reason\":\"%s\",\"base\":\"%s\"}}",
           (unsigned long)millis(), m == Mode::Mqtt ? "mqtt" : "serial", reason, consoleBaseTopic().c_str());
  Serial.println(note);                               // always tell a Serial listener
  if (m == Mode::Mqtt) {
    print(note);                                      // and the MQTT listener (first Console/Out line)
    print('\n');
  }
}

void ConsoleOut::onInput(bool fromMqtt) {
  if (fromMqtt && mode_ == Mode::Serial && mqttService.isConnected()) {
    setMode(Mode::Mqtt, "mqtt_input");
  } else if (!fromMqtt && mode_ == Mode::Mqtt) {
    setMode(Mode::Serial, "serial_input");
  }
}

void ConsoleOut::pump() {
  const bool up = mqttService.isConnected();
  if (up != lastMqttUp_) {
    lastMqttUp_ = up;
    setMode(up ? Mode::Mqtt : Mode::Serial, up ? "mqtt_connected" : "mqtt_disconnected");
  } else if (!up && mode_ == Mode::Mqtt) {
    setMode(Mode::Serial, "mqtt_disconnected");
  }
  if (mode_ != Mode::Mqtt || !mutex_) return;

  const String topic = consoleOutTopic();
  pumpTask_ = (void*)xTaskGetCurrentTaskHandle();   // our own prints go to Serial meanwhile
  for (int n = 0; n < kMaxPublishPerPump; n++) {
    String line;
    if (!lock()) break;
    if (!g_lines.empty()) {
      line = std::move(g_lines.front());
      g_lines.pop_front();
      g_queuedBytes -= line.length();
    }
    unlock();
    if (line.length() == 0) break;
    if (!mqttService.publishLine(topic.c_str(), line)) {
      dropped_++;
    }
  }
  pumpTask_ = nullptr;
}
