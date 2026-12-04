#ifndef MQTT_SERVICE_H
#define MQTT_SERVICE_H

#include <Arduino.h>
#include <PubSubClient.h>

// Two transports behind one service (WiFiConfig::mqttTransport / mqttVersion):
//   mqtt:// + MQTT 3.1.1          -> PubSubClient (original path)
//   mqtts:// ws:// wss:// or 3.1  -> ESP-IDF esp-mqtt (own task; received messages are queued
//                                    and handled in loop() by the same callback)
class MQTTService {
public:
  bool begin(const char* broker, int port, const char* clientId, const char* username, const char* password);
  void publish();
  void checkSubscribeCommands();
  void loop();
  bool isConnected() const;
  bool isStarted() const { return started; }   // begin() has been called
  bool publishLine(const char* topic, const String& payload);   // Console/Out (main loop only)
  void onEspEvent(int32_t eventId, void* eventData);   // esp-mqtt task
private:
  static const int BUFFER_SIZE = 4096;
  bool useEsp = false;
  bool started = false;
  void* espClient = nullptr;          // esp_mqtt_client_handle_t
  volatile bool espConnected = false;
  void* rxQueue = nullptr;            // QueueHandle_t of EspRxMsg*
  String rxTopic;                     // fragment reassembly (esp-mqtt task only)
  String rxData;
  bool beginEsp(const char* clientId, const char* username, const char* password);
  bool publishRaw(const char* topic, const String& payload);
  int bufferSize() const;

  bool connected = false;
  bool reconnectCooldownMode = false;
  unsigned long nextReconnectAttemptMs = 0;
  static const uint8_t MAX_RECONNECT_ATTEMPTS = 5;
  static const unsigned long RECONNECT_COOLDOWN_MS = 60000UL;

  bool connectAndSubscribe(const char* clientId, const char* username, const char* password);
  void reconnect(const char* clientId, const char* username, const char* password);
};

extern MQTTService mqttService;
extern PubSubClient client;

#endif
