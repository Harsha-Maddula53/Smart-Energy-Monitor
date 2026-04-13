/*
 * ============================================================
 *  IoT Smart Energy Monitor v5.0
 *  ESP32 + ACS712 + Voltage Divider + LCD 16x2
 *  + 2-Channel Relay (SRD-24VDC) + Active Buzzer
 *  + 18650 Li-ion + MT3608 Boost + TP4056 Charger
 *
 *  Power System:
 *  USB-C → TP4056 → 18650 Battery → MT3608 → 9V out
 *  MT3608 VOUT → VIN of ESP32 + ACS712 + Relay VCC
 *
 *  Voltage Divider (wait for resistor kit):
 *  Use 10kΩ (top) + 2.2kΩ (bottom) for stable reading
 *  Current temporary: 220+220Ω (top) + 150Ω (bottom)
 * ============================================================
 */

#include <WiFi.h>
#include <WebServer.h>
#include <math.h>
#include <LiquidCrystal_I2C.h>

// LCD
LiquidCrystal_I2C lcd(0x27, 16, 2);

// Web Server
WebServer server(80);

// ─────────────────────────────────────────────
//  WiFi Credentials
// ─────────────────────────────────────────────
const char* ssid     = "YOUR_WIFI_NAME";
const char* password = "YOUR_WIFI_PASSWORD";

// ─────────────────────────────────────────────
//  Pin Definitions
// ─────────────────────────────────────────────
#define LED_PIN      2    // Built-in LED
#define RELAY1_PIN   26   // Relay IN1 — Load 1 (Motor)
#define RELAY2_PIN   25   // Relay IN2 — Load 2 (future LED)
#define BUZZER_PIN   27   // Buzzer I/O pin
#define CURRENT_PIN  34   // ACS712 OUT
#define VOLTAGE_PIN  35   // Voltage divider tap

// ─────────────────────────────────────────────
//  Relay Logic
//  SRD-24VDC relay with optocoupler:
//  LOW  = relay energised (load CONNECTED)
//  HIGH = relay de-energised (load DISCONNECTED)
//  This is ACTIVE LOW logic
// ─────────────────────────────────────────────
#define RELAY_NORMAL    HIGH    // load connected
#define RELAY_TRIP       LOW  // load disconnected

// ─────────────────────────────────────────────
//  Sensor Calibration
// ─────────────────────────────────────────────
const float ACS_SENSITIVITY = 0.185;  // ACS712-5A
float       ACS_ZERO_OFFSET = 2.5;    // auto-calibrated

// ESP32 ADC
const float ADC_REF = 3.3;
const int   ADC_MAX = 4095;

// ─────────────────────────────────────────────
//  Voltage Divider Ratio
//  Temporary: 220+220 top + 150 bottom = 590/150
//  After resistor kit: change to 12200.0/2200.0
// ─────────────────────────────────────────────
const float VDIV_RATIO = 12200.0 / 2200.0;

// ─────────────────────────────────────────────
//  Settings
// ─────────────────────────────────────────────
const float TARIFF_PER_KWH    = 6.0;
const float OVERCURRENT_LIMIT = 0.8;   // lowered for 18650 safety
const float HIGH_LOAD_LIMIT   = 0.3;
const long  PRINT_INTERVAL    = 1000;

// ─────────────────────────────────────────────
//  Global Variables
// ─────────────────────────────────────────────
float         totalEnergyWh = 0.0;
float         gVoltage      = 0.0;
float         gCurrent      = 0.0;
float         gPower        = 0.0;
float         gEnergymWh    = 0.0;
float         gCostPaise    = 0.0;
String        gLoadStatus   = "IDLE";
bool          gRelayTripped = false;
unsigned long lastPrintTime  = 0;
unsigned long lastEnergyTime = 0;
unsigned long startTime      = 0;
int overloadCount = 0;
bool faultDetected = false;

// ─────────────────────────────────────────────
//  Web Server JSON
// ─────────────────────────────────────────────
void handleData() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  String json = "{";
  json += "\"voltage\":"   + String(gVoltage,    2) + ",";
  json += "\"current\":"   + String(gCurrent,    3) + ",";
  json += "\"power\":"     + String(gPower,      2) + ",";
  json += "\"energy\":"    + String(gEnergymWh,  2) + ",";
  json += "\"cost\":"      + String(gCostPaise,  4) + ",";
  json += "\"status\":\""  + gLoadStatus + "\",";
  json += "\"relay\":"     + String(gRelayTripped ? "true" : "false");
  json += "}";
  server.send(200, "application/json", json);
}

// ─────────────────────────────────────────────
//  READ RMS CURRENT (ACS712)
// ─────────────────────────────────────────────
float readRMSCurrent() {
  long sumSquares = 0;
  int  samples    = 500;
  for (int i = 0; i < samples; i++) {
    int   raw  = analogRead(CURRENT_PIN);
    float volt = raw * (ADC_REF / ADC_MAX);
    float curr = (volt - ACS_ZERO_OFFSET) / ACS_SENSITIVITY;
    if (abs(curr) < 0.02) curr = 0;  // remove tiny noise
    sumSquares += (long)(curr * curr * 1000);
    delayMicroseconds(200);
  }
  float rms = sqrt((float)sumSquares / samples / 1000.0);
  if (rms < 0.05) rms = 0.0;
  return rms;
}

// ─────────────────────────────────────────────
//  READ DC VOLTAGE (Voltage Divider)
// ─────────────────────────────────────────────
float readDCVoltage() {
  long sum     = 0;
  int  samples = 500;
  for (int i = 0; i < samples; i++) {
    sum += analogRead(VOLTAGE_PIN);
    delayMicroseconds(200);
  }
  float avgRaw      = sum / (float)samples;
  float adcVoltage  = avgRaw * (ADC_REF / ADC_MAX);
  float actualVolt  = adcVoltage * VDIV_RATIO*1.1;
  if (actualVolt < 0.5) actualVolt = 0.0;
  return actualVolt;
}

// ─────────────────────────────────────────────
//  SETUP
// ─────────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  delay(500);

  // Pin setup
  pinMode(LED_PIN,    OUTPUT);
  pinMode(RELAY1_PIN, OUTPUT);
  pinMode(RELAY2_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);

  // Safe initial states — relays ON (load connected), buzzer silent
  digitalWrite(LED_PIN,    LOW);
  digitalWrite(RELAY1_PIN, RELAY_NORMAL);
  digitalWrite(RELAY2_PIN, RELAY_NORMAL);
  digitalWrite(BUZZER_PIN, LOW);

  // LCD init
  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0);
  lcd.print("Energy Monitor");
  lcd.setCursor(0, 1);
  lcd.print("Starting");

  Serial.println("=================================");
  Serial.println("  IoT Smart Energy Monitor v5.0 ");
  Serial.println("  18650 + MT3608 + Relay + Buzzer");
  Serial.println("=================================");

  // Auto-calibrate ACS712 zero offset
  Serial.println("Calibrating current sensor...");
  long sum = 0;
  for (int i = 0; i < 500; i++) {
    sum += analogRead(CURRENT_PIN);
    delay(2);
  }
  ACS_ZERO_OFFSET = (sum / 500.0) * (ADC_REF / ADC_MAX);
  Serial.print("Zero offset calibrated: ");
  Serial.println(ACS_ZERO_OFFSET, 4);

  // WiFi connect
  Serial.print("Connecting to WiFi");
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);
  int attempts = 0;
  while (WiFi.status() != WL_CONNECTED && attempts < 40) {
    delay(500);
    Serial.print(".");
    attempts++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\nWiFi Connected!");
    Serial.print("IP: "); Serial.println(WiFi.localIP());
    lcd.clear();
    lcd.setCursor(0, 0); lcd.print("WiFi Connected!");
    lcd.setCursor(0, 1); lcd.print(WiFi.localIP());
    delay(2000);
    server.on("/data", handleData);
    server.begin();
    Serial.print("Dashboard URL: http://");
    Serial.print(WiFi.localIP()); Serial.println("/data");
  } else {
    Serial.println("\nWiFi failed — offline mode.");
    lcd.clear();
    lcd.setCursor(0, 0); lcd.print("WiFi Failed!");
    lcd.setCursor(0, 1); lcd.print("Offline Mode");
    delay(2000);
  }

  startTime      = millis();
  lastEnergyTime = millis();
  Serial.println("\nMonitoring started!\n");
}

// ─────────────────────────────────────────────
//  LOOP
// ─────────────────────────────────────────────
void loop() {
  server.handleClient();

  unsigned long now = millis();

  // Read sensors
  gCurrent = readRMSCurrent();
  gCurrent = round(gCurrent * 100.0) / 100.0;
  if (gCurrent < 0.1) {
  gCurrent = 0;
}
  gVoltage = readDCVoltage();
  gPower   = gVoltage * gCurrent;

  // Energy accumulation
  float deltaHours = (now - lastEnergyTime) / 3600000.0;
  totalEnergyWh   += gPower * deltaHours;
  lastEnergyTime   = now;

  gEnergymWh = totalEnergyWh * 1000.0;
  float energyKwh = totalEnergyWh / 1000.0;
  gCostPaise = energyKwh * TARIFF_PER_KWH * 100.0;

  // ── Load Status ──────────────────────────────
  if      (gCurrent > OVERCURRENT_LIMIT) gLoadStatus = "OVERLOAD";
  else if (gCurrent > HIGH_LOAD_LIMIT)   gLoadStatus = "HIGH LOAD";
  else if (gCurrent > 0.08)              gLoadStatus = "NORMAL";
  else                                   gLoadStatus = "LOW/NO LOAD";

  // ── Relay + Buzzer + LED ─────────────────────
  static unsigned long lastLedTime  = 0;
  static unsigned long lastBuzzTime = 0;
  static bool ledState  = false;
  static bool buzzState = false;

// 🔴 OVERLOAD CONDITION
if (gCurrent > OVERCURRENT_LIMIT && millis() > 2000) {

  overloadCount++;

  if (overloadCount >= 3) {   // require 3 continuous detections
    faultDetected = true;
  }

  if (faultDetected) {
    gRelayTripped = true;

    // 🔧 FORCE OFF TEST (IMPORTANT)
    digitalWrite(RELAY1_PIN, LOW);

    // Fast buzzer
    if (now - lastBuzzTime >= 150) {
      lastBuzzTime = now;
      buzzState = !buzzState;
      digitalWrite(BUZZER_PIN, buzzState);
    }

    // Fast LED blink
    if (now - lastLedTime >= 100) {
      lastLedTime = now;
      ledState = !ledState;
      digitalWrite(LED_PIN, ledState);
    }

    Serial.println("[EVENT] Overload Fault Detected!");
  }
}

// 🟡 HIGH LOAD CONDITION
else if (gCurrent > HIGH_LOAD_LIMIT) {

  gRelayTripped = false;
  digitalWrite(RELAY1_PIN, RELAY_NORMAL);

  // Slow warning beep
  if (now - lastBuzzTime >= 800) {
    lastBuzzTime = now;
    digitalWrite(BUZZER_PIN, HIGH);
    delay(80);
    digitalWrite(BUZZER_PIN, LOW);
  }

  // Slow LED blink
  if (now - lastLedTime >= 500) {
    lastLedTime = now;
    ledState = !ledState;
    digitalWrite(LED_PIN, ledState);
  }
}

// 🟢 NORMAL CONDITION
else {

  gRelayTripped = false;
  digitalWrite(RELAY1_PIN, RELAY_NORMAL);
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(LED_PIN, LOW);

  // Reset fault system
  overloadCount = 0;
  faultDetected = false;
}

  unsigned long uptimeSec = (now - startTime) / 1000;

  // ── Serial + LCD update every 1 second ───────
  if (now - lastPrintTime >= PRINT_INTERVAL) {
    lastPrintTime = now;

    Serial.println("─────────────────────────────────");
    Serial.print("Voltage across load  : "); Serial.print(gVoltage,    2); Serial.println(" V");
    Serial.print("Current through load : "); Serial.print(gCurrent,    3); Serial.println(" A");
    Serial.print("Power consumed       : "); Serial.print(gPower,      2); Serial.println(" W");
    Serial.print("Energy consumed      : "); Serial.print(gEnergymWh,  2); Serial.println(" mWh");
    Serial.print("Cost                 : "); Serial.print(gCostPaise,  4); Serial.println(" paise");
    Serial.print("Load Status          : "); Serial.println(gLoadStatus);
    Serial.print("Relay 1              : "); Serial.println(gRelayTripped ? "TRIPPED" : "ON");
    Serial.print("Uptime               : "); Serial.print(uptimeSec);      Serial.println(" sec");
    if (gRelayTripped) Serial.println("!! OVERLOAD — Relay tripped, load disconnected!");

    // LCD
    lcd.setCursor(0, 0);
    lcd.print("V:");
    lcd.print(gVoltage, 1);
    lcd.print("V I:");
    lcd.print(gCurrent, 2);
    lcd.print("A ");

    lcd.setCursor(0, 1);
    if (faultDetected) {
  lcd.print("FAULT: OVERLOAD ");
  } else {
      lcd.print("P:");
      lcd.print(gPower, 1);
      lcd.print("W E:");
      lcd.print(gEnergymWh, 0);
      lcd.print("mWh ");
    }
  }

  delay(50);
}
