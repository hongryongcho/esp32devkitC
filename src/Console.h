// Board text output: logs, ba+ replies, JSON Lines protocol (replies, in/out streams), status JSON.
//
// Where it goes ("console mode"):
//   SERIAL : written to Serial (USB) as before.
//   MQTT   : collected per line and published to BAGO/<mode><no>/Console/Out from the main loop
//            (one MQTT message per line). Nothing is written to Serial.
// Switching (all switches are announced on Serial as {"v":1,"t":"console","d":{"mode":...}}):
//   MQTT connects            -> MQTT       MQTT drops               -> SERIAL
//   command line from Serial -> SERIAL     command line from MQTT   -> MQTT
// Commands are accepted from both links in either mode; Console/In carries the same lines
// as Serial (ba+... or {"v":1,...}). See UART_COMMAND_PROTOCOL.md §3.9.
#pragma once

#include <Arduino.h>

class ConsoleOut : public Print {
public:
  enum class Mode : uint8_t { Serial = 0, Mqtt = 1 };

  void begin();                       // call once in setup() (creates the line-queue mutex)
  size_t write(uint8_t c) override;
  size_t write(const uint8_t* buf, size_t size) override;
  using Print::write;
  void flush() override;

  Mode mode() const { return mode_; }
  const char* modeName() const { return mode_ == Mode::Mqtt ? "mqtt" : "serial"; }
  void onInput(bool fromMqtt);        // a command line arrived on that link
  void pump();                        // main loop: follow MQTT state, publish queued lines
  uint32_t dropped() const { return dropped_; }

private:
  void setMode(Mode m, const char* reason);
  void endLine();                     // caller holds the mutex
  bool lock();
  void unlock();

  volatile Mode mode_ = Mode::Serial;
  bool lastMqttUp_ = false;
  void* mutex_ = nullptr;             // SemaphoreHandle_t
  void* pumpTask_ = nullptr;          // TaskHandle_t while pump() publishes
  char line_[2048];
  size_t lineLen_ = 0;
  uint32_t dropped_ = 0;
};

extern ConsoleOut Console;

// Topics for the console link: BAGO/<mode><no>/Console/In | Out
String consoleBaseTopic();
String consoleInTopic();
String consoleOutTopic();
