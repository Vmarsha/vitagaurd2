/*
  VitaGuard ESP32 Firmware (final build: no ECG, LEDs, buzzer or button)
    - DS18B20  -> body temperature (1-Wire, GPIO4, 4.7k pull-up to 3V3)  sent in
  C
    - MAX30102 -> heart rate + SpO2 (I2C 0x57, VIN = 5V)
    - MPU6050  -> fall detection    (I2C 0x68)
    - SSD1306  -> 0.96" OLED        (I2C 0x3C)
    I2C bus: SDA = GPIO21, SCL = GPIO22 (shared by MAX30102, MPU6050, OLED)
  Missing sensors are sent as null (never a fake number) and retried every 30 s.
  Libraries: SparkFun MAX3010x, Adafruit MPU6050, Adafruit Unified Sensor,
             OneWire, DallasTemperature, ArduinoJson (v7), Adafruit SSD1306,
  Adafruit GFX
*/

#include "MAX30105.h"
#include "spo2_algorithm.h"
#include <Adafruit_GFX.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_SSD1306.h>
#include <Adafruit_Sensor.h>
#include <ArduinoJson.h>
#include <DallasTemperature.h>
#include <HTTPClient.h>
#include <OneWire.h>
#include <WiFi.h>
#include <Wire.h>

// ====================== CONFIG ======================
// WiFi name/password, backend address and device key live in secrets.h,
// which is NOT uploaded to GitHub. First time: copy secrets.example.h to
// secrets.h (same folder) and fill in your values.
#include "secrets.h"

const char *DEVICE_ID = "ESP32-001";
const char *PATIENT_ID =
    "PT-783"; // used only until the device is paired in the dashboard

const unsigned long SEND_INTERVAL_MS = 2000;
const unsigned long SENSOR_RETRY_MS = 30000;
// =================================================================

// ---- pins ----
#define ONE_WIRE_BUS 4

// ---- fall detection (g) ----
#define FREE_FALL_G 0.4
#define IMPACT_G 2.5
#define FALL_WINDOW_MS 1000

// ---- MAX30102 ----
#define BUFFER_SIZE 100     // 4 s of samples at 25 Hz (library default)
#define RECALC_EVERY 25     // recompute HR/SpO2 every 25 new samples (~1 s)
#define FINGER_IR_MIN 50000 // below this there is no finger on the sensor

MAX30105 particleSensor;
Adafruit_MPU6050 mpu;
OneWire oneWire(ONE_WIRE_BUS);
DallasTemperature tempSensor(&oneWire);
Adafruit_SSD1306 display(128, 64, &Wire, -1);

bool maxOk = false, mpuOk = false, oledOk = false;
unsigned long lastSensorRetry = 0;

uint32_t irBuffer[BUFFER_SIZE], redBuffer[BUFFER_SIZE];
int bufCount = 0, newSamples = 0;
int32_t spo2Value = 0, hrValue = 0;
int8_t spo2Valid = 0, hrValid = 0;
bool fingerPresent = false;

float lastTempC = NAN;
bool tempRequested = false;
unsigned long tempRequestedAt = 0;

bool inFreeFall = false;
unsigned long freeFallAt = 0;
bool fallPending = false; // latched until the backend confirms it
bool fallAlarm = false;   // local alarm, stays on until the button is pressed
unsigned long lastMpuRead = 0;

String riskLevel = "UNKNOWN";
int lastNews2 = -1;
bool backendOk = false;
unsigned long lastSend = 0;
unsigned long lastWifiAttempt = 0;

// ------------------------------------------------------------------
void initSensors() {
  if (!maxOk) {
    maxOk = particleSensor.begin(Wire, I2C_SPEED_FAST);
    if (maxOk) {
      // ledBrightness, sampleAverage, ledMode(2=Red+IR), sampleRate,
      // pulseWidth, adcRange
      particleSensor.setup(60, 4, 2, 100, 411, 4096); // 100 Hz / avg 4 = 25 Hz
      Serial.println("[OK] MAX30102");
    } else {
      Serial.println("[--] MAX30102 not found (check VIN=5V, SDA21/SCL22)");
    }
  }
  if (!mpuOk) {
    mpuOk = mpu.begin();
    if (mpuOk) {
      mpu.setAccelerometerRange(
          MPU6050_RANGE_8_G); // 8 g so impacts aren't clipped
      mpu.setGyroRange(MPU6050_RANGE_500_DEG);
      mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
      Serial.println("[OK] MPU6050");
    } else {
      Serial.println("[--] MPU6050 not found");
    }
  }
  lastSensorRetry = millis();
}

void setup() {
  Serial.begin(115200);
  Wire.begin();
  Wire.setClock(400000); // faster I2C = shorter OLED / sensor blocking

  oledOk = display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  if (oledOk) {
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(2);
    display.setCursor(4, 20);
    display.print("VitaGuard");
    display.display();
  }

  analogReadResolution(12);

  tempSensor.begin();
  tempSensor.setWaitForConversion(false); // non-blocking DS18B20
  initSensors();

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiAttempt = millis();
  Serial.println("VitaGuard node ready.");
}

// ------------------------------------------------------------------
void ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED)
    return;
  if (millis() - lastWifiAttempt > 10000) {
    Serial.println("WiFi lost, reconnecting...");
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    lastWifiAttempt = millis();
  }
}

void pollMax30102() {
  if (!maxOk)
    return;
  particleSensor.check();
  while (particleSensor.available()) {
    uint32_t red = particleSensor.getFIFORed();
    uint32_t ir = particleSensor.getFIFOIR();
    particleSensor.nextSample();

    if (bufCount < BUFFER_SIZE) {
      redBuffer[bufCount] = red;
      irBuffer[bufCount] = ir;
      bufCount++;
    } else {
      memmove(redBuffer, redBuffer + 1, (BUFFER_SIZE - 1) * sizeof(uint32_t));
      memmove(irBuffer, irBuffer + 1, (BUFFER_SIZE - 1) * sizeof(uint32_t));
      redBuffer[BUFFER_SIZE - 1] = red;
      irBuffer[BUFFER_SIZE - 1] = ir;
    }
    newSamples++;

    fingerPresent = ir > FINGER_IR_MIN;
    if (!fingerPresent) {
      bufCount = 0;
      newSamples = 0;
      hrValid = spo2Valid = 0;
    }
  }

  if (bufCount == BUFFER_SIZE && newSamples >= RECALC_EVERY) {
    newSamples = 0;
    maxim_heart_rate_and_oxygen_saturation(irBuffer, BUFFER_SIZE, redBuffer,
                                           &spo2Value, &spo2Valid, &hrValue,
                                           &hrValid);
  }
}

void pollTemperature() {
  if (!tempRequested) {
    tempSensor.requestTemperatures();
    tempRequested = true;
    tempRequestedAt = millis();
  } else if (millis() - tempRequestedAt >= 800) { // 12-bit conversion = 750 ms
    float c = tempSensor.getTempCByIndex(0);
    lastTempC = (c == DEVICE_DISCONNECTED_C || c < -50) ? NAN : c;
    tempRequested = false;
  }
}

void pollFall() {
  if (!mpuOk || millis() - lastMpuRead < 20)
    return; // ~50 Hz
  lastMpuRead = millis();
  sensors_event_t a, g, t;
  mpu.getEvent(&a, &g, &t);
  float mag =
      sqrt(sq(a.acceleration.x) + sq(a.acceleration.y) + sq(a.acceleration.z)) /
      9.81;

  if (mag < FREE_FALL_G) {
    inFreeFall = true;
    freeFallAt = millis();
  }
  if (inFreeFall && mag > IMPACT_G && millis() - freeFallAt <= FALL_WINDOW_MS) {
    fallPending = true;
    fallAlarm = true;
    inFreeFall = false;
    Serial.println("!!! FALL DETECTED");
  }
  if (inFreeFall && millis() - freeFallAt > FALL_WINDOW_MS)
    inFreeFall = false;
}

// ------------------------------------------------------------------
bool hrOk() {
  return maxOk && fingerPresent && hrValid && hrValue >= 20 && hrValue <= 250;
}
bool spo2Ok() {
  return maxOk && fingerPresent && spo2Valid && spo2Value >= 50 &&
         spo2Value <= 100;
}

void sendReading() {
  if (WiFi.status() != WL_CONNECTED) {
    backendOk = false;
    return;
  }

  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["patient_id"] = PATIENT_ID;
  doc["temperature_unit"] = "C";
  if (hrOk())
    doc["heart_rate"] = hrValue;
  else
    doc["heart_rate"] = nullptr;
  if (spo2Ok())
    doc["spo2"] = spo2Value;
  else
    doc["spo2"] = nullptr;
  if (!isnan(lastTempC))
    doc["temperature"] = lastTempC;
  else
    doc["temperature"] = nullptr;
  doc["ecg_raw"] = nullptr; // no ECG module in this build
  doc["ecg_leads_off"] = true;
  doc["wifi_rssi"] = WiFi.RSSI();
  doc["fall_detected"] = fallPending;

  String body;
  serializeJson(doc, body);

  HTTPClient http;
  http.setTimeout(3000);
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  if (strlen(DEVICE_API_KEY) > 0)
    http.addHeader("X-Device-Key", DEVICE_API_KEY);
  int code = http.POST(body);

  if (code == 200) {
    backendOk = true;
    fallPending = false; // backend has it now
    JsonDocument resp;
    if (!deserializeJson(resp, http.getString())) {
      riskLevel = resp["risk_level"] | "UNKNOWN";
      lastNews2 = resp["news2_score"] | -1;
    }
  } else {
    backendOk = false;
    if (code == 401)
      Serial.println("Backend rejected device key (check DEVICE_API_KEY)");
  }
  Serial.printf("POST %d | %s | risk=%s\n", code, body.c_str(),
                riskLevel.c_str());
  http.end();
}

// ------------------------------------------------------------------
void updateAlarms() {
  // No LEDs/buzzer/button in this build: the fall banner on the OLED clears
  // itself after 10 s.
  if (fallAlarm && millis() - freeFallAt > 10000)
    fallAlarm = false;
}

void updateDisplay() {
  static unsigned long lastDraw = 0;
  if (!oledOk || millis() - lastDraw < 500)
    return;
  lastDraw = millis();

  display.clearDisplay();
  display.setTextSize(1);
  display.setCursor(0, 0);
  display.printf("%s  %s", PATIENT_ID,
                 WiFi.status() != WL_CONNECTED ? "NO WIFI"
                 : backendOk                   ? "LIVE"
                                               : "NO SERVER");

  display.setCursor(0, 14);
  if (isnan(lastTempC))
    display.print("Temp : --");
  else
    display.printf("Temp : %.1f C", lastTempC);

  display.setCursor(0, 26);
  if (!maxOk)
    display.print("HR   : sensor off");
  else if (!fingerPresent)
    display.print("HR   : place finger");
  else if (hrOk())
    display.printf("HR   : %d bpm", (int)hrValue);
  else
    display.print("HR   : measuring..");

  display.setCursor(0, 38);
  if (spo2Ok())
    display.printf("SpO2 : %d %%", (int)spo2Value);
  else
    display.print("SpO2 : --");

  display.setCursor(0, 52);
  if (fallAlarm)
    display.print("!! FALL DETECTED !!");
  else if (lastNews2 >= 0)
    display.printf("%s  NEWS2 %d", riskLevel.c_str(), lastNews2);
  else
    display.print(riskLevel);
  display.display();
}

// ------------------------------------------------------------------
void loop() {
  ensureWiFi();
  pollMax30102();
  pollTemperature();
  pollFall();

  if ((!maxOk || !mpuOk) && millis() - lastSensorRetry > SENSOR_RETRY_MS)
    initSensors();

  // Send on schedule, or immediately when a fall happens
  if (millis() - lastSend >= SEND_INTERVAL_MS ||
      (fallPending && millis() - lastSend > 300)) {
    lastSend = millis();
    sendReading();
  }

  updateAlarms();
  updateDisplay();
}
