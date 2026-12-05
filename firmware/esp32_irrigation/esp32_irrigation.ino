/*
  Smart Irrigation & Crop Monitoring System - ESP32 firmware (Arduino IDE)

  STATUS: written for the project's pin layout but NOT run on real hardware by the author of
  this file. Test it step by step (sensor first, then relay with no pump, then pump).

  Wiring (as given by the team)
    FC-28 / YL-69 soil moisture sensor, analog output (AO) -> GPIO 34  (ADC1, safe with Wi-Fi)
    1-channel 5V relay module, IN                          -> GPIO 27
    Pump: separate 9V supply through the relay's COM / NO contacts. Never power the pump from the ESP32.
    Share GND between the ESP32, sensor and relay module.

  What it does
    1. Reads the soil sensor (average of several samples).
    2. AUTO mode : raw > DRY_THRESHOLD  -> pump ON;  raw < WET_THRESHOLD -> pump OFF
                   (resistive sensor: HIGHER raw value = DRYER soil).
    3. Sends {"device_id", "moisture_raw", "pump_on"} to the Flask server every POST_INTERVAL_MS.
    4. Polls GET /api/command so the website can change thresholds / mode and queue a manual ON/OFF.
    5. Safety: pump is forced OFF after MAX_PUMP_RUN_MS of continuous running. The server may lower
       this limit (max_run_seconds) but can never raise it above the compiled-in value.
    6. Weather (added in the upgraded server): /api/command may contain "weather_hold":true. This only
       SUPPRESSES an automatic pump start while rain is forecast. It never turns the pump on, never
       affects a manual ON command, and is cleared whenever the server cannot be reached.
       /api/command may also contain "force_off":true (server safety) which switches the pump off
       in any mode. Older servers simply do not send these fields and everything works as before.

  No extra libraries are needed (only the ESP32 core: WiFi, HTTPClient).
*/

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>

// ------------------- EDIT THESE -------------------
const char* WIFI_SSID     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
// Deployed site on Railway (HTTPS). For a local Flask server use e.g. "http://192.168.1.50:5000" instead.
const char* SERVER_BASE   = "https://smartirrigation-production-ff1c743b.up.railway.app";
// Railway: the DEVICE_KEY variable on the SmartIrrigation service. Local: printed by app.py (also instance/device_key.txt)
const char* DEVICE_KEY    = "PASTE_DEVICE_KEY_HERE";
const char* DEVICE_ID     = "esp32-01";

const bool RELAY_ACTIVE_LOW = true;   // most 5V relay modules switch ON when the pin is LOW. Check yours!
// --------------------------------------------------

const int SOIL_PIN  = 34;
const int RELAY_PIN = 27;

int dryThreshold = 3500;   // raw above this -> soil dry  -> pump ON   (can be changed from the website)
int wetThreshold = 3000;   // raw below this -> soil wet  -> pump OFF
bool manualMode  = false;  // website can switch this
bool pumpOn      = false;
bool weatherHold = false;  // set by the server: skip an AUTOMATIC start (rain expected)
unsigned long maxRunMs = 5UL * 60UL * 1000UL;   // may be lowered by the server, never raised

const unsigned long POST_INTERVAL_MS = 5000;
const unsigned long POLL_INTERVAL_MS = 5000;
const unsigned long MAX_PUMP_RUN_MS  = 5UL * 60UL * 1000UL;  // 5 minutes safety cut-off

unsigned long lastPost = 0, lastPoll = 0, pumpStartedAt = 0;

void setPump(bool on) {
  if (on == pumpOn) return;
  pumpOn = on;
  digitalWrite(RELAY_PIN, (on != RELAY_ACTIVE_LOW) ? HIGH : LOW);
  pumpStartedAt = on ? millis() : 0;
  Serial.println(on ? "Pump ON" : "Pump OFF");
}

int readMoistureRaw() {
  long sum = 0;
  for (int i = 0; i < 16; i++) { sum += analogRead(SOIL_PIN); delay(5); }
  return (int)(sum / 16);
}

void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.printf("Connecting to %s", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) { delay(500); Serial.print("."); }
  Serial.println(WiFi.status() == WL_CONNECTED ? "\nWi-Fi connected" : "\nWi-Fi failed (will retry)");
}

// Very small JSON helpers (avoid an extra library): find  "key":value  in a flat JSON string.
String jsonValue(const String& body, const char* key) {
  String needle = String("\"") + key + "\":";
  int i = body.indexOf(needle);
  if (i < 0) return "";
  i += needle.length();
  while (i < (int)body.length() && body[i] == ' ') i++;
  int j = i;
  if (body[i] == '"') { i++; j = body.indexOf('"', i); }
  else { while (j < (int)body.length() && body[j] != ',' && body[j] != '}') j++; }
  return body.substring(i, j);
}

// Uses TLS for https:// URLs and plain HTTP otherwise.
void beginRequest(HTTPClient& http, WiFiClientSecure& client, const char* path) {
  String url = String(SERVER_BASE) + path;
  if (url.startsWith("https://")) http.begin(client, url);
  else http.begin(url);
}

void postReading(int raw) {
  if (WiFi.status() != WL_CONNECTED) return;
  WiFiClientSecure secureClient;
  secureClient.setInsecure();   // skips certificate check; fine for sensor data, pin a CA cert for stricter security
  HTTPClient http;
  beginRequest(http, secureClient, "/api/sensor");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  String payload = String("{\"device_id\":\"") + DEVICE_ID + "\",\"moisture_raw\":" + raw +
                   ",\"pump_on\":" + (pumpOn ? "true" : "false") + "}";
  int code = http.POST(payload);
  Serial.printf("POST /api/sensor -> %d  %s\n", code, payload.c_str());
  http.end();
}

void pollCommand() {
  if (WiFi.status() != WL_CONNECTED) return;
  WiFiClientSecure secureClient;
  secureClient.setInsecure();
  HTTPClient http;
  beginRequest(http, secureClient, "/api/command");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  int code = http.GET();
  if (code == 200) {
    String body = http.getString();
    String mode = jsonValue(body, "mode");
    String cmd  = jsonValue(body, "command");
    String dry  = jsonValue(body, "dry_threshold");
    String wet  = jsonValue(body, "wet_threshold");
    if (dry.toInt() > 0 && wet.toInt() >= 0 && wet.toInt() < dry.toInt()) { dryThreshold = dry.toInt(); wetThreshold = wet.toInt(); }
    manualMode = (mode == "manual");

    // Weather hold: only ever a reason NOT to start automatically. Anything but a literal true clears it.
    weatherHold = (jsonValue(body, "weather_hold") == "true");

    // Server-side run limit: accept only values that make the limit stricter than the compiled-in one.
    long runS = jsonValue(body, "max_run_seconds").toInt();
    if (runS >= 10 && (unsigned long)runS * 1000UL <= MAX_PUMP_RUN_MS) maxRunMs = (unsigned long)runS * 1000UL;
    else maxRunMs = MAX_PUMP_RUN_MS;

    // Server safety: switch off in any mode.
    if (jsonValue(body, "force_off") == "true") {
      Serial.println("Server requested safety OFF");
      setPump(false);
    } else if (manualMode) {
      if (cmd == "on") setPump(true);
      else if (cmd == "off") setPump(false);
    }
  } else {
    Serial.printf("GET /api/command -> %d\n", code);
    weatherHold = false;   // cannot verify the forecast flag: fall back to plain sensor control
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);   // start with pump OFF
  analogReadResolution(12);                                  // 0..4095
  connectWiFi();
}

void loop() {
  int raw = readMoistureRaw();

  // Automatic threshold logic (with a gap between the two thresholds so the pump doesn't chatter)
  if (!manualMode) {
    if (raw > dryThreshold) { if (!weatherHold) setPump(true); }   // a hold only blocks a START
    else if (raw < wetThreshold) setPump(false);
  }

  // Safety cut-off
  if (pumpOn && millis() - pumpStartedAt > maxRunMs) {
    Serial.println("Safety cut-off: pump ran too long");
    setPump(false);
  }

  unsigned long now = millis();
  if (now - lastPoll >= POLL_INTERVAL_MS) { lastPoll = now; connectWiFi(); pollCommand(); }
  if (now - lastPost >= POST_INTERVAL_MS) { lastPost = now; postReading(raw); }
  delay(200);
}
