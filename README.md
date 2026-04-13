# IoT Smart Energy Monitor

**Real-time energy monitoring system with ML load classification and AI assistant**

Built by an EEE student at Chaitanya Bharathi Institute of Technology (CBIT)

---

## Project Overview

This project monitors electrical power consumption of any connected load in real time. It measures voltage, current, power, and energy — displays them on an LCD, sends data over WiFi to a live browser dashboard, classifies the connected load using a trained Random Forest ML model, and provides an AI assistant for circuit analysis.

---

## Features

- Real-time voltage, current, power, and energy measurement
- 16x2 LCD display showing live readings
- WiFi-based live dashboard with real-time graphs
- Automatic overload protection using relay module
- Buzzer alert on overload
- Random Forest ML model to identify connected load type
- AI assistant (Groq/Llama 3) for circuit analysis and fault detection
- Rechargeable 18650 Li-ion battery with MT3608 boost converter
- TP4056 Type-C charging for batteries

---

## Hardware Components

| Component | Purpose |
|---|---|
| ESP32 DevKit V1 | Microcontroller + WiFi |
| ACS712 5A Current Sensor | Measures current through load |
| Voltage Divider (10kΩ + 2.2kΩ) | Measures DC supply voltage |
| 16x2 LCD with I2C (0x27) | Local display |
| 2-Channel Relay Module (HL-52S) | Auto power cutoff on overload |
| Active Buzzer (3-pin) | Audio alert on overload |
| 18650 Li-ion Battery (2x) | Rechargeable power supply |
| MT3608 Boost Converter | Boosts 7.4V → 9V stable |
| TP4056 Type-C Charger | Charges 18650 batteries |
| DC Motors (as load) | Test loads |
| Resistors (100Ω, 150Ω, 220Ω) | Test loads |
| Green LED | Test load |

---

## Circuit Connections

### Power System
```
USB-C → TP4056 (B+/B-) → 18650 Battery Holder → MT3608 (VIN) → 9V output
```

### ESP32 Pin Mapping
```
GPIO2  → Built-in LED (overload indicator)
GPIO21 → LCD SDA
GPIO22 → LCD SCL
GPIO25 → Relay IN2 (Load 2 - future)
GPIO26 → Relay IN1 (Load 1 - Motor)
GPIO27 → Buzzer I/O
GPIO34 → ACS712 OUT (current sensor)
GPIO35 → Voltage divider tap
VIN    → MT3608 VOUT+ (9V)
GND    → Common ground
```

### Voltage Divider
```
MT3608 VOUT+ (9V)
      |
    10kΩ
      |
      |————→ GPIO35
      |
    2.2kΩ
      |
     GND
```

### ACS712 + Relay + Load Circuit
```
MT3608 9V → ACS712 (L) → ACS712 (N) → Relay COM → Relay NO → Motor → GND
                                    |
                               Voltage Divider → GPIO35
```

### Relay Module
```
Signal side: GND → ESP32 GND | IN1 → GPIO26 | IN2 → GPIO25 | VCC → ESP32 5V
Power side:  JDVcc → MT3608 9V (with yellow jumper connecting JDVcc to Vcc)
```

### Buzzer
```
VCC → ESP32 3.3V | GND → GND | I/O → GPIO27
```

### LCD I2C
```
VCC → ESP32 VIN | GND → GND | SDA → GPIO21 | SCL → GPIO22
```

---

## Software Setup

### 1. Arduino IDE (ESP32)

Install ESP32 board support:
- File → Preferences → paste URL:
  `https://dl.espressif.com/dl/package_esp32_index.json`
- Tools → Board Manager → search ESP32 → install version **2.0.17**
- Select board: **ESP32 Dev Module**

Install library:
- Sketch → Include Library → Manage Libraries → search **LiquidCrystal I2C** → install

Open `Energy_Monitor.ino` and update:
```cpp
const char* ssid     = "YOUR_WIFI_NAME";
const char* password = "YOUR_WIFI_PASSWORD";
```

Upload to ESP32. Note the IP address shown in Serial Monitor.

### 2. Python ML Server

Install dependencies:
```bash
pip install flask flask-cors numpy scikit-learn requests joblib groq
```

Open `ml_server.py` and update:
```python
ESP32_IP = "http://YOUR_ESP32_IP_HERE"
```

Run the server:
```bash
python ml_server.py
```

### 3. Dashboard

Open `dashboard.html` in any browser and update these lines:
```javascript
const ESP32 = 'http://YOUR_ESP32_IP_HERE';
const GROQ_API_KEY = 'YOUR_GROQ_API_KEY_HERE';
```

Get a free Groq API key at: https://console.groq.com

Make sure your laptop and ESP32 are on the **same WiFi/hotspot**.

---

## ML Model Training

The system uses a Random Forest classifier to identify connected loads.

**Trained loads in this project:**
- Green LED
- 100 Ohm Resistor
- 150 Ohm Resistor
- 220 Ohm Resistor
- 2 DC Motors in Series

**To train new loads:**
1. Connect the load to the circuit
2. Open dashboard → ML panel
3. Type the load name
4. Click Train (collects 8 samples automatically)
5. Repeat for each load type

**To add more samples to existing load:**
- Type the same name and click Train again — existing data is preserved

---

## System Architecture

```
18650 Battery → MT3608 (9V) → ESP32
                               |
              ACS712 ──────── GPIO34 (current)
              Voltage Div ─── GPIO35 (voltage)
              LCD ──────────── GPIO21/22 (I2C)
              Relay ────────── GPIO26 (load control)
              Buzzer ───────── GPIO27 (alert)
                               |
                             WiFi
                               |
                    ┌──────────┴──────────┐
               ML Server              Dashboard
             (Python/Groq)          (Browser HTML)
                    │                     │
            Load Classification      Live Graphs
            AI Assistant             Relay Status
            Training API             Battery Health
```

---

## Relay Logic

The HL-52S relay module uses **active LOW** logic:
```
IN1 = LOW  → relay energised → load CONNECTED (normal operation)
IN1 = HIGH → relay off       → load DISCONNECTED (overload protection)
```

---

## Thresholds

| Parameter | Value | Action |
|---|---|---|
| Current > 0.6A | Overload | Relay trips, buzzer beeps fast |
| Current > 0.3A | High Load | Slow buzzer warning |
| Battery < 6V | Critical | Dashboard alert |
| Battery 6-7V | Warning | Dashboard alert |

---

## Files

| File | Description |
|---|---|
| `Energy_Monitor.ino` | ESP32 Arduino code |
| `ml_server.py` | Python ML + AI server |
| `dashboard.html` | Live browser dashboard |
| `training_data.json` | Saved training samples |
| `energy_labels.json` | Trained load labels |
| `energy_model.pkl` | Trained RF model (auto-generated) |

---

## Resume Description

> Designed and implemented an IoT-based Smart Energy Monitoring System using ESP32, ACS712 current sensor, and a voltage divider for real-time power measurement. Built a WiFi-based live dashboard with real-time graphs and a Random Forest ML model for automatic load identification. Integrated an AI assistant (Groq/Llama 3) for real-time circuit analysis and fault detection. Implemented automatic overload protection using a relay module with buzzer alert. Powered by a rechargeable 18650 Li-ion battery system with MT3608 boost conversion and TP4056 Type-C charging.

---

## Future Scope

- Add second load monitoring channel (Relay 2 ready)
- PCB design to replace breadboard
- Mobile app (PWA)
- Cloud data logging
- Multi-device energy comparison
