#!/usr/bin/env python3
"""
VitaGuard ESP32 simulator - sends live, continuously changing fake sensor data
to the backend exactly like the real board does (same JSON, same endpoint).

Mimics:  DS18B20 temperature (C) | MAX30102 heart rate + SpO2 | MPU6050 fall flag
No extra packages needed (Python 3.8+ standard library only).

Quick start (backend must be running on port 8000):
    python3 vitaguard_simulator.py
Scenarios:
    python3 vitaguard_simulator.py --scenario normal        # stable patient (default)
    python3 vitaguard_simulator.py --scenario fever         # temp climbs, HR rises
    python3 vitaguard_simulator.py --scenario hypoxia       # SpO2 drops, HR rises
    python3 vitaguard_simulator.py --scenario deteriorate   # slowly gets worse, then critical
    python3 vitaguard_simulator.py --scenario cycle         # normal -> fever -> hypoxia -> recover, loops
Other options:
    --url http://localhost:8000/api/hardware/ingest
    --device-id ESP32-001  --patient-id PT-959  --key <DEVICE_API_KEY if set in .env>
    --interval 2           seconds between readings (firmware sends every ~2 s)
    --dropouts             randomly simulate finger lifted off the sensor
    --fall                 send one fall event after ~60 s (press F + Enter any time for a fall)
Press Ctrl+C to stop.
"""
import argparse, json, math, random, sys, threading, time, urllib.request, urllib.error

# ---------------------------------------------------------------- scenarios
# Each scenario gives target values (hr, spo2, temp_c) as function of elapsed seconds.
def normal(t):      return 74, 98.0, 36.8
def fever(t):
    k = min(t / 150.0, 1.0)                     # ramps up over 2.5 min
    return 74 + 36 * k, 98 - 1.5 * k, 36.8 + 2.4 * k
def hypoxia(t):
    k = min(t / 120.0, 1.0)
    return 74 + 38 * k, 98 - 11 * k, 36.8 + 0.4 * k
def deteriorate(t):
    k = min(t / 240.0, 1.0)                     # 4 min slide into critical
    return 74 + 55 * k, 98 - 14 * k, 36.8 + 2.9 * k
def cycle(t):
    p = t % 360                                  # 6 min loop
    if p < 90:   return normal(p)
    if p < 180:  return fever(p - 90)
    if p < 270:  return hypoxia(p - 180)
    k = (p - 270) / 90.0                         # recovery
    h, s, c = hypoxia(120); n = normal(0)
    return h + (n[0] - h) * k, s + (n[1] - s) * k, c + (n[2] - c) * k

SCENARIOS = {"normal": normal, "fever": fever, "hypoxia": hypoxia,
             "deteriorate": deteriorate, "cycle": cycle}

class Sensors:
    """Smooth, noisy values that wander toward the scenario target."""
    def __init__(self, scenario):
        self.scn = SCENARIOS[scenario]
        self.t0 = time.time()
        h, s, c = self.scn(0)
        self.hr, self.spo2, self.temp = h, s, c
        self.finger_off_until = 0
    def step(self, dropouts=False):
        t = time.time() - self.t0
        th, ts, tc = self.scn(t)
        # first-order lag toward target + random walk noise (sensors never jump)
        self.hr   += (th - self.hr)   * 0.15 + random.gauss(0, 0.9)
        self.spo2 += (ts - self.spo2) * 0.10 + random.gauss(0, 0.25)
        self.temp += (tc - self.temp) * 0.05 + random.gauss(0, 0.02)   # DS18B20 is slow
        # breathing-linked HR wobble (respiratory sinus arrhythmia)
        hr = self.hr + 2.0 * math.sin(2 * math.pi * t / 4.5)
        spo2 = min(100.0, max(50.0, self.spo2))
        # finger-off dropout: MAX30102 gives no valid HR/SpO2
        if dropouts and time.time() > self.finger_off_until and random.random() < 0.02:
            self.finger_off_until = time.time() + random.uniform(4, 10)
        finger_off = time.time() < self.finger_off_until
        return {
            "heart_rate": None if finger_off else int(round(min(max(hr, 30), 220))),
            "spo2":       None if finger_off else int(round(spo2)),
            "temperature": round(self.temp, 2),
        }

def post(url, body, key):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    if key: req.add_header("X-Device-Key", key)
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status, r.read().decode()

def main():
    ap = argparse.ArgumentParser(description="VitaGuard ESP32 data simulator")
    ap.add_argument("--url", default="http://localhost:8000/api/hardware/ingest")
    ap.add_argument("--device-id", default="ESP32-001")
    ap.add_argument("--patient-id", default=None, help="optional; if the device is already paired in the dashboard it is ignored")
    ap.add_argument("--key", default=None, help="X-Device-Key (only if DEVICE_API_KEY is set in backend/.env)")
    ap.add_argument("--scenario", choices=SCENARIOS, default="normal")
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--dropouts", action="store_true")
    ap.add_argument("--fall", action="store_true")
    a = ap.parse_args()

    sim = Sensors(a.scenario)
    fall_flag = threading.Event()
    def keys():
        for line in sys.stdin:
            if line.strip().lower() == "f": fall_flag.set()
    threading.Thread(target=keys, daemon=True).start()

    print(f"VitaGuard simulator -> {a.url}\n device={a.device_id} scenario={a.scenario}  (Ctrl+C to stop, F+Enter = fall)\n")
    start, n, fell = time.time(), 0, False
    while True:
        v = sim.step(a.dropouts)
        fall = fall_flag.is_set()
        if a.fall and not fell and time.time() - start > 60: fall, fell = True, True
        fall_flag.clear()
        body = {"device_id": a.device_id, "temperature_unit": "C",
                "heart_rate": v["heart_rate"], "spo2": v["spo2"], "temperature": v["temperature"],
                "ecg_raw": None, "ecg_leads_off": True, "fall_detected": fall}
        if a.patient_id: body["patient_id"] = a.patient_id
        n += 1
        try:
            code, _ = post(a.url, body, a.key)
            status = f"OK {code}"
        except urllib.error.HTTPError as e:
            status = f"HTTP {e.code}  {e.read().decode()[:120]}"
        except Exception as e:
            status = f"FAILED ({e}) - is the backend running?"
        print(f"#{n:04d}  HR={body['heart_rate']!s:>4}  SpO2={body['spo2']!s:>4}  Temp={body['temperature']:.2f}C"
              f"{'  FALL!' if fall else ''}   {status}")
        time.sleep(a.interval)

if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: print("\nStopped.")
