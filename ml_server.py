"""
IoT Smart Energy Monitor — ML Classification Server v2
Supervised Learning with Random Forest — trains on real data

Install:
pip install flask flask-cors numpy scikit-learn requests joblib

Run:
python ml_server.py
"""

from flask import Flask, jsonify, request
from flask_cors import CORS
import numpy as np
from collections import deque
import threading
import time
import requests
import os
import json

# scikit-learn
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import LabelEncoder
import joblib

app = Flask(__name__)
CORS(app)

# ── Config ────────────────────────────────────────────────
ESP32_IP    = "http://YOUR_ESP32_IP_HERE"
BUFFER_SIZE = 20
MODEL_FILE  = "energy_model.pkl"
LABELS_FILE = "energy_labels.json"
DATA_FILE   = "training_data.json"

# ── State ─────────────────────────────────────────────────
data_buffer  = deque(maxlen=BUFFER_SIZE)
history_log  = deque(maxlen=50)

# Training state
is_training      = False
training_label   = ""
training_buffer  = []
TRAINING_SAMPLES = 8

# ML Model
rf_model       = None
label_encoder  = LabelEncoder()
trained_labels = []

# Training dataset (persisted to file)
training_data = {
    "features": [],
    "labels":   []
}

latest_result = {
    "label":        "COLLECTING DATA",
    "confidence":   0,
    "prediction":   "NOT TRAINED YET",
    "pred_conf":    0,
    "trained_on":   [],
    "training":     False,
    "train_progress": 0,
    "voltage":      0,
    "current":      0,
    "power":        0,
    "energy":       0,
    "cost":         0,
    "status":       "IDLE",
    "features":     {},
    "history":      []
}

# ── Load saved model ──────────────────────────────────────
def load_model():
    global rf_model, trained_labels, training_data, label_encoder
    try:
        if os.path.exists(MODEL_FILE) and os.path.exists(LABELS_FILE):
            rf_model      = joblib.load(MODEL_FILE)
            with open(LABELS_FILE, "r") as f:
                trained_labels = json.load(f)
            label_encoder.fit(trained_labels)
            print(f"[ML] Model loaded! Trained on: {trained_labels}")
        if os.path.exists(DATA_FILE):
            with open(DATA_FILE, "r") as f:
                training_data = json.load(f)
            print(f"[ML] Training data loaded: {len(training_data['labels'])} samples")
    except Exception as e:
        print(f"[ML] Could not load model: {e}")

# ── Save model ────────────────────────────────────────────
def save_model():
    try:
        joblib.dump(rf_model, MODEL_FILE)
        with open(LABELS_FILE, "w") as f:
            json.dump(trained_labels, f)
        with open(DATA_FILE, "w") as f:
            json.dump(training_data, f)
        print(f"[ML] Model saved! Labels: {trained_labels}")
    except Exception as e:
        print(f"[ML] Could not save model: {e}")

# ── Feature Extraction ────────────────────────────────────
def extract_features(readings):
    if len(readings) < 3:
        return None

    currents = [r["current"] for r in readings]
    powers   = [r["power"]   for r in readings]
    voltages = [r["voltage"] for r in readings]

    features = {
        "current_mean":  np.mean(currents),
        "current_std":   np.std(currents),
        "current_min":   np.min(currents),
        "current_max":   np.max(currents),
        "current_range": np.max(currents) - np.min(currents),
        "power_mean":    np.mean(powers),
        "power_std":     np.std(powers),
        "power_max":     np.max(powers),
        "power_range":   np.max(powers) - np.min(powers),
        "voltage_mean":  np.mean(voltages),
        "voltage_std":   np.std(voltages),
        "variability":   np.std(currents) / (np.mean(currents) + 0.01),
        "power_factor":  np.mean(powers) / (np.mean(voltages) * np.mean(currents) + 0.001),
    }
    return features

def features_to_vector(f):
    return [
        f["current_mean"], f["current_std"],  f["current_min"],
        f["current_max"],  f["current_range"], f["power_mean"],
        f["power_std"],    f["power_max"],f["power_range"],   f["voltage_mean"],
        f["voltage_std"],  f["variability"],   f["power_factor"],
    ]

# ── Rule-based fallback classifier ───────────────────────
# ── Rule-based fallback classifier ───────────────────────
def rule_classify(features):
    if features is None:
        return "COLLECTING DATA", 0

    I = features["current_mean"]
    V = features["variability"]

    # 1. No load (noise filter)
    if I < 0.05:
        return "NO LOAD", 100

    # 2. Light load
    elif I <= 0.1 and V < 0.3:
        return "LIGHT LOAD", 85

    # 3. Overload (highest priority)
    elif I > 1.0:
        return "OVERLOAD", 99

    # 4. Heavy load
    elif I > 0.6:
        return "HEAVY LOAD", 90

    # 5. Multi-device / medium load
    elif I > 0.25:
        return "MULTI-DEVICE", 85

    # 6. Motor detection (based on variability)
    elif I > 0.1 and V > 0.35:
        if I > 0.2:
            return "MOTOR (RUNNING)", 82
        else:
            return "MOTOR (STARTING)", 82

    # 7. Default
    else:
        return "ACTIVE LOAD", 72

# ── Predict using trained RF model ───────────────────────
def ml_predict(features):
    global rf_model, label_encoder, trained_labels
    if rf_model is None or features is None:
        return None, 0
    try:
        vec   = np.array(features_to_vector(features)).reshape(1, -1)
        pred  = rf_model.predict(vec)[0]
        proba = rf_model.predict_proba(vec)[0]
        conf  = int(max(proba) * 100)
        label = label_encoder.inverse_transform([pred])[0]
        return label, conf
    except Exception as e:
        print(f"[ML] Predict error: {e}")
        return None, 0

# ── Train model ───────────────────────────────────────────
def train_model():
    global rf_model, label_encoder, trained_labels
    try:
        X = np.array([features_to_vector(f) for f in training_data["features"]])
        y_raw = training_data["labels"]

        trained_labels = list(set(training_data["labels"]))
        label_encoder.fit(trained_labels)
        y = label_encoder.transform(y_raw)

        rf_model = RandomForestClassifier(
            n_estimators=100,
            random_state=42,
            max_depth=10,
            min_samples_split=2
        )
        rf_model.fit(X, y)
        save_model()
        print(f"[ML] Model trained! Classes: {trained_labels}, Samples: {len(y)}")
        return True
    except Exception as e:
        print(f"[ML] Training error: {e}")
        return False

# ── Background polling ────────────────────────────────────
def poll_esp32():
    global latest_result, is_training, training_buffer

    print(f"[ML] Polling ESP32 at {ESP32_IP}")

    while True:
        try:
            r = requests.get(ESP32_IP + "/data", timeout=2)
            if r.status_code == 200:
                d = r.json()
                reading = {
                    "current": float(d.get("current", 0)),
                    "voltage": float(d.get("voltage", 0)),
                    "power":   float(d.get("power",   0)),
                    "energy":  float(d.get("energy",  0)),
                    "cost":    float(d.get("cost",    0)),
                    "status":  d.get("status", "IDLE"),
                    "time":    time.strftime("%H:%M:%S")
                }
                if reading["current"] < 0.02:
                    reading["current"] = 0
                if not is_training and reading["current"] < 0.05:
                    training_buffer = []
                    data_buffer.clear()
                data_buffer.append(reading)

                features = extract_features(list(data_buffer))

                # ── Training mode ─────────────────────────
                if is_training:
                    training_buffer.append(reading)
                    print(f"[TRAIN] Samples: {len(training_buffer)}")
                    progress = int((len(training_buffer) / TRAINING_SAMPLES) * 100)

                    if len(training_buffer) >= TRAINING_SAMPLES:
                        print(f"[TRAIN COMPLETE] Label: {training_label}")
                        # Extract features from training window
                        train_features = extract_features(training_buffer)
                        if train_features is not None and train_features["current_mean"] > 0.05:
                            training_data["features"].append(train_features)
                            training_data["labels"].append(training_label)
                            if training_label not in trained_labels:
                                trained_labels.append(training_label)
                            success = train_model()
                            print("[DEBUG] Labels:", trained_labels)
                            print("[DEBUG] Samples:", len(training_data["labels"]))
                            latest_result["trained_on"] = trained_labels

                            print(f"[ML] Training complete for '{training_label}': {success}")

                        is_training    = False
                        training_buffer = []
                        progress        = 100

                    latest_result["training"]      = True
                    latest_result["train_progress"] = progress
                    latest_result["train_label"]    = training_label

                else:
                    latest_result["training"]       = False
                    latest_result["train_progress"] = 0

                # ── Prediction ────────────────────────────
                rule_label, rule_conf = rule_classify(features)

                # Use RF model if trained
                pred_label, pred_conf = ml_predict(features)
                if features and features["current_mean"] < 0.03:
                  pred_label = None
                  pred_conf  = 0

                # If RF model is trained, use its prediction as main label
                # Rule-based is only used as fallback when no training exists
                if pred_label:
                    display_label = pred_label
                    display_conf  = pred_conf
                elif features and features["current_mean"] < 0.05:
                    display_label = "NO LOAD"
                    display_conf  = 98
                else:
                    display_label = "TRAIN MODEL TO IDENTIFY"
                    display_conf  = 0

                # Log
                history_log.append({
                    "time":       reading["time"],
                    "label":      display_label,
                    "confidence": display_conf,
                    "current":    round(reading["current"], 3),
                    "power":      round(reading["power"],   2),
                })

                latest_result.update({
                    "label":       display_label,   # main label = RF prediction
                    "confidence":  display_conf,
                    "rule_label":  rule_label,       # kept for internal use only
                    "rule_conf":   rule_conf,
                    "prediction":  pred_label if pred_label else "TRAIN MODEL TO IDENTIFY",
                    "pred_conf":   pred_conf,
                    "trained_on":  trained_labels,
                    "voltage":     round(reading["voltage"], 2),
                    "current":     round(reading["current"], 3),
                    "power":       round(reading["power"],   2),
                    "energy":      round(reading["energy"],  2),
                    "cost":        round(reading["cost"],    4),
                    "status":      reading["status"],
                    "features":    {k: round(v, 4) for k, v in (features or {}).items()},
                    "history":     list(history_log)[-10:],
                    "buffer_size": len(data_buffer)
                })

                print(f"[ML] {reading['time']} | I:{reading['current']:.3f}A | "
                      f"Load:{display_label}({display_conf}%)")

        except Exception as e:
            print(f"[ML] ESP32 unreachable: {e}")
            latest_result["label"]      = "ESP32 OFFLINE"
            latest_result["prediction"] = "OFFLINE"

        time.sleep(1)

# ── API Routes ────────────────────────────────────────────
@app.route("/ml", methods=["GET"])
def get_ml():
    latest_result["trained_on"] = trained_labels
    if is_training:
        return jsonify({
            "status": "TRAINING",
            "progress": 0,
            "prediction": None,
            "confidence": 0,
            "trained_on": trained_labels
        })
    return jsonify(latest_result)

@app.route("/train/start", methods=["POST"])
def start_training():
    global is_training, training_label, training_buffer
    data  = request.get_json()
    label = data.get("label", "").strip()
    if not label:
        return jsonify({"error": "Label required"}), 400
    is_training     = True
    training_label  = label
    training_buffer = []
    print(f"[ML] Training started for: '{label}'")
    return jsonify({"status": "training", "label": label, "samples": TRAINING_SAMPLES})

@app.route("/train/delete-label", methods=["POST"])
def delete_label():
    global rf_model, trained_labels, training_data
    data  = request.get_json()
    label = data.get("label", "").strip()
    if not label:
        return jsonify({"error": "Label required"}), 400

    # Remove all samples with this label
    new_features = []
    new_labels   = []
    for f, l in zip(training_data["features"], training_data["labels"]):
        if l != label:
            new_features.append(f)
            new_labels.append(l)

    training_data["features"] = new_features
    training_data["labels"]   = new_labels

    print(f"[ML] Deleted label: '{label}', remaining samples: {len(new_labels)}")

    # Retrain if data still exists
    if len(new_labels) > 0:
        train_model()
    else:
        rf_model       = None
        trained_labels = []
        for f in [MODEL_FILE, LABELS_FILE, DATA_FILE]:
            if os.path.exists(f): os.remove(f)

    return jsonify({"status": "deleted", "label": label, "remaining": len(new_labels)})

@app.route("/train/info", methods=["GET"])
def train_info():
    counts = {}
    for label in training_data["labels"]:
        counts[label] = counts.get(label, 0) + 1
    return jsonify({
        "total_samples": len(training_data["labels"]),
        "label_counts":  counts,
        "trained_on":    trained_labels
    })

@app.route("/train/status", methods=["GET"])
def train_status():
    return jsonify({
        "training":  is_training,
        "label":     training_label,
        "progress":  int((len(training_buffer) / TRAINING_SAMPLES) * 100),
        "trained_on": trained_labels
    })

@app.route("/train/delete", methods=["POST"])
def delete_model():
    global rf_model, trained_labels, training_data
    rf_model       = None
    trained_labels = []
    training_data  = {"features": [], "labels": []}
    for f in [MODEL_FILE, LABELS_FILE, DATA_FILE]:
        if os.path.exists(f): os.remove(f)
    return jsonify({"status": "deleted"})

@app.route("/ask", methods=["POST"])
def ask_claude():
    try:
        from groq import Groq

        data     = request.get_json()
        messages = data.get("messages", [])
        system   = data.get("system", "")
        api_key  = data.get("api_key", "").strip()

        print(f"[AI] Groq API key starts with: {api_key[:15]}...")

        client = Groq(api_key=api_key)

        groq_messages = [{"role": "system", "content": system}] + messages

        response = client.chat.completions.create(
            model       = "llama-3.1-8b-instant",
            messages    = groq_messages,
            max_tokens  = 500,
            temperature = 0.7
        )

        reply = response.choices[0].message.content
        print(f"[AI] Groq reply: {reply[:60]}...")
        return jsonify({"reply": reply})

    except Exception as e:
        print(f"[AI] Error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/history", methods=["GET"])
def get_history():
    return jsonify(list(history_log))

# ── Main ──────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 55)
    print("  IoT Energy Monitor — ML Server v2")
    print("=" * 55)
    print(f"ESP32 IP : {ESP32_IP}")
    print(f"ML API   : http://localhost:5000/ml")
    print(f"Train    : POST http://localhost:5000/train/start")
    print("=" * 55)

    load_model()

    t = threading.Thread(target=poll_esp32, daemon=True)
    t.start()

    app.run(host="0.0.0.0", port=5000, debug=False)
