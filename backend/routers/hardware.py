"""
Hardware ingestion — receives an ESP32 POST every ~2 seconds.

What happens to each reading:
  1. Sensor values are validated. Missing / impossible values (null, -1,
     out of physiological range) become NULL — they are never stored as
     real vitals.
  2. Temperature arrives in °C (DS18B20) and is stored in °F for the model.
  3. BP / respiratory rate can't be measured by the hardware. The most recent
     manual reading is reused if it is less than CARRY_FORWARD_HOURS old;
     otherwise the model gets population defaults. Either way the reading's
     `imputed_features` column records exactly what was not measured.
  4. The Random Forest prediction and NEWS2 are both computed and stored.
  5. A fall always raises the risk to at least HIGH and triggers an alert.
  6. Alerts go through the cooldown in clinical_alerts.process_alert.

Security: if DEVICE_API_KEY is set in backend/.env, the ESP32 must send the
same value in the `X-Device-Key` header or the reading is rejected.
"""
import os
import threading
from fastapi import APIRouter, HTTPException, BackgroundTasks, Header, Depends
from database import get_connection
from schemas import HardwarePayload
from routers.websocket import broadcast_patient_telemetry
import ml_service
from auth import ANY_STAFF
from news2 import calculate_news2
from clinical_alerts import process_alert, calculate_deterioration, RISK_RANK

router = APIRouter(prefix="/api/hardware", tags=["hardware"])
_lock             = threading.Lock()
_latest_by_device: dict[str, dict] = {}
# Latest ECG batch per device. Kept in memory only (250 samples/s would grow
# the SQLite file by ~1 GB a week); only the last raw value goes in the DB.
_ecg_by_device: dict[str, dict] = {}

DEFAULT_PATIENT_ID   = os.getenv("DEFAULT_PATIENT_ID", "PT-101")
CARRY_FORWARD_HOURS  = float(os.getenv("CARRY_FORWARD_HOURS", "6"))
POPULATION_DEFAULTS  = {"heart_rate": 75.0, "spo2": 98.0, "temperature": 98.6,
                        "respiratory_rate": 16.0, "blood_pressure_systolic": 120.0,
                        "blood_pressure_diastolic": 80.0}

# Physiologically plausible ranges. Anything outside is treated as a sensor fault.
VALID_HR     = (20, 250)
VALID_SPO2   = (50, 100)
VALID_TEMP_C = (25.0, 45.0)


def _in_range(value, rng):
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if rng[0] <= v <= rng[1] else None


def _check_device_key(x_device_key: str | None):
    expected = os.getenv("DEVICE_API_KEY")
    if expected and x_device_key != expected:
        raise HTTPException(401, "Invalid or missing X-Device-Key header")


def _normalise_temperature(payload: HardwarePayload):
    """Return (temp_c, temp_f) or (None, None) if the reading is invalid."""
    t = payload.temperature
    if t is None:
        return None, None
    t = float(t)
    if payload.temperature_unit.upper() == "F" or t > 60:   # clearly Fahrenheit
        t = (t - 32.0) * 5.0 / 9.0
    temp_c = _in_range(t, VALID_TEMP_C)
    if temp_c is None:
        return None, None
    return round(temp_c, 2), round(temp_c * 9.0 / 5.0 + 32.0, 1)


def _resolve_patient(payload: HardwarePayload) -> str:
    """Which patient does this reading belong to?
    1. the patient this device is paired with in the dashboard (Admit Patient)
    2. otherwise the PATIENT_ID the firmware sends — and pair it automatically
    3. otherwise DEFAULT_PATIENT_ID
    So you can move an ESP32 to another patient from the dashboard without
    re-flashing it."""
    with get_connection() as conn:
        paired = conn.execute("SELECT patient_id FROM patients WHERE device_id=?",
                              (payload.device_id,)).fetchone()
        if paired:
            return paired["patient_id"]
        if payload.patient_id:
            conn.execute("UPDATE patients SET device_id=? WHERE patient_id=? AND device_id IS NULL",
                         (payload.device_id, payload.patient_id))
            return payload.patient_id
    return DEFAULT_PATIENT_ID


@router.post("/ingest")
async def ingest(payload: HardwarePayload, background_tasks: BackgroundTasks,
                 x_device_key: str | None = Header(default=None)):
    _check_device_key(x_device_key)
    patient_id = _resolve_patient(payload)

    hr   = _in_range(payload.heart_rate, VALID_HR)
    spo2 = _in_range(payload.spo2, VALID_SPO2)
    temp_c, temp_f = _normalise_temperature(payload)
    ecg  = payload.ecg_raw if (payload.ecg_raw is not None and payload.ecg_raw >= 0
                               and not payload.ecg_leads_off) else None

    # --- values the hardware cannot measure ---------------------------------
    age, sbp, dbp, rr, carried = 55, None, None, None, False
    with get_connection() as conn:
        p = conn.execute("SELECT age FROM patients WHERE patient_id=?", (patient_id,)).fetchone()
        if p and p["age"]:
            age = int(p["age"])
        last = conn.execute(
            "SELECT blood_pressure_systolic, blood_pressure_diastolic, respiratory_rate "
            "FROM readings WHERE patient_id=? AND source != 'hardware' "
            "AND blood_pressure_systolic IS NOT NULL "
            "AND created_at >= datetime('now', ?) ORDER BY id DESC LIMIT 1",
            (patient_id, f"-{CARRY_FORWARD_HOURS} hours")).fetchone()
        if last:
            sbp, dbp, rr = (last["blood_pressure_systolic"], last["blood_pressure_diastolic"],
                            last["respiratory_rate"])
            carried = True

    measured = {"heart_rate": hr, "spo2": spo2, "temperature": temp_f,
                "respiratory_rate": rr, "blood_pressure_systolic": sbp,
                "blood_pressure_diastolic": dbp}
    imputed = [k for k, v in measured.items() if v is None]
    model_input = {k: (v if v is not None else POPULATION_DEFAULTS[k]) for k, v in measured.items()}
    model_input["age"] = age

    # --- ML prediction --------------------------------------------------------
    condition = risk_level = doctor_name = department = doctor_contact = doctor_email = None
    model_confidence = clinical_reasoning = None
    if temp_f is None and hr is None and spo2 is None:
        condition, risk_level = "No valid sensor data", None  # nothing real to predict on
    else:
        try:
            pred = ml_service.predict_risk(model_input, patient_id=patient_id)
            condition, risk_level = pred["condition"], pred["risk_level"]
            doctor_name, department = pred["doctor_name"], pred["department"]
            doctor_contact, doctor_email = pred["doctor_contact"], pred["doctor_email"]
            model_confidence = pred.get("model_confidence")
            clinical_reasoning = pred.get("clinical_reasoning")
        except Exception as e:
            print(f"[Hardware] AI error: {e}")

    # --- fall detection overrides --------------------------------------------
    if payload.fall_detected:
        condition = f"Fall Detected (vitals: {condition})" if condition else "Fall Detected"
        if RISK_RANK.get(risk_level or "", 0) < RISK_RANK["HIGH"]:
            risk_level = "HIGH"
        if not doctor_name:
            doc = ml_service.assign_doctor("General Medicine", patient_id)
            doctor_name, department = doc["doctor_name"], doc["department"]
            doctor_contact, doctor_email = doc["contact_number"], doc["email"]

    # --- NEWS2 baseline (only measured values are scored) ---------------------
    news = calculate_news2(respiratory_rate=rr, spo2=spo2, systolic_bp=sbp,
                           heart_rate=hr, temperature_c=temp_c)

    deterioration = calculate_deterioration(patient_id, {
        "heart_rate": hr, "spo2": spo2, "temperature": temp_f,
        "fall_detected": payload.fall_detected})

    with get_connection() as conn:
        cur = conn.execute(
            """INSERT INTO readings (
                patient_id, source, device_id, age, heart_rate, spo2,
                temperature, respiratory_rate,
                blood_pressure_systolic, blood_pressure_diastolic,
                ecg_raw, fall_detected, condition, risk_level,
                doctor_name, department, doctor_contact, doctor_email,
                deterioration_score, news2_score, news2_risk, news2_complete,
                imputed_features, model_confidence, clinical_reasoning, wifi_rssi
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (patient_id, "hardware", payload.device_id, age, hr, spo2,
             temp_f, rr, sbp, dbp, ecg, int(payload.fall_detected),
             condition, risk_level, doctor_name, department,
             doctor_contact, doctor_email,
             deterioration["score"], news["score"], news["risk"], int(news["complete"]),
             ",".join(imputed) or None, model_confidence, clinical_reasoning, payload.wifi_rssi))
        reading_id = cur.lastrowid
        row = conn.execute("SELECT * FROM readings WHERE id=?", (reading_id,)).fetchone()

    record = dict(row)
    with _lock:
        _latest_by_device[payload.device_id] = record
        prev = _ecg_by_device.get(payload.device_id, {}).get("samples", [])
        new = [] if payload.ecg_leads_off else list(payload.ecg_samples or [])
        # keep a rolling window of the last 8 seconds
        window = max(1, payload.ecg_sample_rate) * 8
        _ecg_by_device[payload.device_id] = {
            "device_id": payload.device_id,
            "patient_id": patient_id,
            "sample_rate": payload.ecg_sample_rate,
            "samples": (prev + new)[-window:] if new else ([] if payload.ecg_leads_off else prev),
            "leads_off": payload.ecg_leads_off,
            "streaming": bool(new),
            "received_at": record.get("created_at"),
        }

    if reading_id is not None and (risk_level in ("HIGH", "CRITICAL", "EMERGENCY") or payload.fall_detected):
        background_tasks.add_task(process_alert, reading_id)

    telemetry = {
        "patient_id":        patient_id,
        "device_id":         payload.device_id,
        "heart_rate":        hr,            # null = sensor not reading
        "spo2":              spo2,
        "temperature_c":     temp_c,
        "temperature_f":     temp_f,
        "ecg":               ecg,
        "ecg_leads_off":     payload.ecg_leads_off,
        "fall_detected":     payload.fall_detected,
        "condition":         condition,
        "risk_level":        risk_level,
        "model_confidence":  model_confidence,
        "news2_score":       news["score"],
        "news2_risk":        news["risk"],
        "news2_complete":    news["complete"],
        "deterioration_score": deterioration["score"],
        "deterioration_trend": deterioration["trend"],
        "not_measured":      imputed,
        "bp_rr_source":      "recent manual entry" if carried else "not available",
        "device_status":     "ONLINE",
        "timestamp":         record.get("created_at"),
    }
    await broadcast_patient_telemetry(patient_id, telemetry)

    # The ESP32 uses risk_level / fall flag to drive its LEDs and buzzer.
    return {
        "status":        "ok",
        "reading_id":    reading_id,
        "condition":     condition,
        "risk_level":    risk_level or "UNKNOWN",
        "news2_score":   news["score"],
        "temperature_c": temp_c,
        "temperature_f": temp_f,
        "not_measured":  imputed,
    }


@router.get("/latest/{device_id}", dependencies=[Depends(ANY_STAFF)])
def get_latest(device_id: str):
    with _lock:
        r = _latest_by_device.get(device_id)
    if r:
        return r
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM readings WHERE device_id=? AND source='hardware' "
            "ORDER BY id DESC LIMIT 1", (device_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No data for this device")
    return dict(row)


@router.get("/ecg/{device_id}", dependencies=[Depends(ANY_STAFF)])
def get_ecg(device_id: str):
    """Latest real ECG samples from the AD8232 (rolling 8 s window)."""
    with _lock:
        ecg = _ecg_by_device.get(device_id)
    if not ecg:
        return {"device_id": device_id, "sample_rate": 250, "samples": [],
                "leads_off": None, "streaming": False, "received_at": None}
    return ecg


@router.get("/history/{device_id}", dependencies=[Depends(ANY_STAFF)])
def get_history(device_id: str, limit: int = 50):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM readings WHERE device_id=? AND source='hardware' "
            "ORDER BY id DESC LIMIT ?", (device_id, min(max(limit, 1), 1000))).fetchall()
    return [dict(r) for r in reversed(rows)]


@router.get("/devices", dependencies=[Depends(ANY_STAFF)])
def list_devices():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT device_id FROM readings WHERE source='hardware'").fetchall()
    return [r["device_id"] for r in rows]
