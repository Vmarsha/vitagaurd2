"""
Dashboard persistence endpoints.

Before this router existed, the React dashboard kept patients and entered
vitals only in browser memory, so everything vanished on refresh, and the
Vitals Entry form posted to an endpoint that didn't exist.

  POST /api/v1/vitals/clinical-entry  -> saves a manual vitals entry, runs the
                                         ML model + NEWS2, sends alerts
  GET  /api/v1/dashboard/state        -> everything the dashboard needs, built
                                         from the database (called on page
                                         load and every few seconds)
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends
from pydantic import BaseModel, Field

import ml_service
from clinical_alerts import calculate_deterioration, process_alert
from database import get_connection
from news2 import calculate_news2
from routers.api_v1 import risk_map, patient_obj
from auth import current_user, audit, user_label
from timeutil import to_local

router = APIRouter(prefix="/api/v1", tags=["dashboard-state"])

ONLINE_SECONDS = 30
HISTORY_POINTS = 20
TREND_MINUTES = 60
METADATA_PATH = Path(__file__).resolve().parent.parent / "models" / "model_metadata.json"

FEATURE_INFO = {
    # key: (label, normal range text, low, high, unit)
    "temperature":              ("Body Temperature", "36.5 - 37.5 °C", 97.7, 99.5, "°F"),
    "spo2":                     ("SpO₂", "95 - 100 %", 95, 100, "%"),
    "blood_pressure_systolic":  ("Systolic BP", "100 - 140 mmHg", 100, 140, "mmHg"),
    "heart_rate":               ("Heart Rate", "60 - 100 BPM", 60, 100, "BPM"),
    "blood_pressure_diastolic": ("Diastolic BP", "60 - 90 mmHg", 60, 90, "mmHg"),
    "respiratory_rate":         ("Respiratory Rate", "12 - 20 /min", 12, 20, "/min"),
    "age":                      ("Age", "—", 0, 200, "yrs"),
}


# ---------------------------------------------------------------------------
# Save a manual vitals entry
# ---------------------------------------------------------------------------
class ClinicalEntry(BaseModel):
    patientId: str
    patientAge: Optional[int] = Field(default=None, ge=0, le=120)
    heartRate: Optional[float] = Field(default=None, ge=0, le=300)
    spO2: Optional[float] = Field(default=None, ge=0, le=100)
    temperature: Optional[float] = Field(default=None, ge=25, le=45)   # °C from the form
    respiratoryRate: float = Field(ge=0, le=80)
    systolicBP: float = Field(ge=0, le=300)
    diastolicBP: float = Field(ge=0, le=200)
    avpuConsciousness: str = "Alert"
    supplementalO2LMin: float = 0
    fallDetected: bool = False
    recordedBy: Optional[str] = None
    clinicalNotes: Optional[str] = None


@router.post("/vitals/clinical-entry")
def save_clinical_entry(entry: ClinicalEntry, background_tasks: BackgroundTasks,
                        user: dict = Depends(current_user)):
    # The logged-in user is recorded, whatever name the form sends
    entry.recordedBy = user_label(user)
    with get_connection() as conn:
        p = conn.execute("SELECT age FROM patients WHERE patient_id=?", (entry.patientId,)).fetchone()
    if not p:
        raise HTTPException(404, f"Patient {entry.patientId} is not admitted")
    age = entry.patientAge or p["age"]

    temp_c = entry.temperature
    temp_f = round(temp_c * 9 / 5 + 32, 1) if temp_c is not None else None
    hr = entry.heartRate if entry.heartRate and entry.heartRate > 0 else None
    spo2 = entry.spO2 if entry.spO2 and entry.spO2 > 0 else None

    vitals = {
        "age": age,
        "heart_rate": hr if hr is not None else 75.0,
        "spo2": spo2 if spo2 is not None else 98.0,
        "temperature": temp_f if temp_f is not None else 98.6,
        "respiratory_rate": entry.respiratoryRate,
        "blood_pressure_systolic": entry.systolicBP,
        "blood_pressure_diastolic": entry.diastolicBP,
    }
    imputed = [k for k, v in (("heart_rate", hr), ("spo2", spo2), ("temperature", temp_f)) if v is None]

    pred = ml_service.predict_risk(vitals, patient_id=entry.patientId)
    news = calculate_news2(
        respiratory_rate=entry.respiratoryRate, spo2=spo2, systolic_bp=entry.systolicBP,
        heart_rate=hr, temperature_c=temp_c,
        on_oxygen=entry.supplementalO2LMin > 0,
        alert=entry.avpuConsciousness.lower() == "alert")

    condition, risk = pred["condition"], pred["risk_level"]
    if entry.fallDetected:
        condition = f"Fall Detected (vitals: {condition})"
        if risk == "LOW":
            risk = "HIGH"

    det = calculate_deterioration(entry.patientId, {
        "heart_rate": hr, "spo2": spo2, "temperature": temp_f,
        "fall_detected": entry.fallDetected})

    with get_connection() as conn:
        cur = conn.execute(
            """INSERT INTO readings (
                patient_id, source, age, heart_rate, spo2, temperature,
                respiratory_rate, blood_pressure_systolic, blood_pressure_diastolic,
                fall_detected, condition, risk_level, doctor_name, department,
                doctor_contact, doctor_email, deterioration_score,
                news2_score, news2_risk, news2_complete, imputed_features,
                avpu, supplemental_o2, recorded_by, clinical_notes,
                model_confidence, clinical_reasoning
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (entry.patientId, "manual", age, hr, spo2, temp_f,
             entry.respiratoryRate, entry.systolicBP, entry.diastolicBP,
             int(entry.fallDetected), condition, risk, pred["doctor_name"], pred["department"],
             pred["doctor_contact"], pred["doctor_email"], det["score"],
             news["score"], news["risk"], int(news["complete"]), ",".join(imputed) or None,
             entry.avpuConsciousness, entry.supplementalO2LMin, entry.recordedBy, entry.clinicalNotes,
             pred.get("model_confidence"), pred.get("clinical_reasoning")))
        reading_id = cur.lastrowid

    if reading_id is not None:
        background_tasks.add_task(process_alert, reading_id)
    audit(user, "VITALS_ENTERED", entry.patientId,
          f"HR={hr}, SpO2={spo2}, T={temp_c}C, RR={entry.respiratoryRate}, BP={entry.systolicBP:g}/{entry.diastolicBP:g}, "
          f"AVPU={entry.avpuConsciousness}, risk={risk}, NEWS2={news['score']}")
    return {
        "success": True,
        "message": f"Vitals saved for {entry.patientId}",
        "reading_id": reading_id,
        "condition": condition,
        "risk_level": risk,
        "news2_score": news["score"],
        "news2_risk": news["risk"],
    }


# ---------------------------------------------------------------------------
# Full dashboard state
# ---------------------------------------------------------------------------
def _f_to_c(f):
    return round((float(f) - 32) * 5 / 9, 1) if f is not None else None


def _status_from_trend(trend: str, risk: str) -> str:
    if risk == "CRITICAL":
        return "CRITICAL"
    if trend in ("RAPID_DETERIORATION", "DETERIORATING"):
        return "DETERIORATING"
    if trend == "MONITORING_REQUIRED" or risk == "HIGH_RISK":
        return "MONITORING"
    return "STABLE"


def _seconds_since(ts: Optional[str]) -> Optional[float]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc).replace(tzinfo=None) if dt.tzinfo is None else datetime.now(timezone.utc)
        return (now - dt).total_seconds()
    except (ValueError, TypeError):
        return None


def _is_fresh(ts: Optional[str]) -> bool:
    elapsed = _seconds_since(ts)
    return elapsed is not None and elapsed < ONLINE_SECONDS


def _importances():
    try:
        return json.loads(METADATA_PATH.read_text())["feature_importances"]
    except Exception:
        return {k: 100 / len(FEATURE_INFO) for k in FEATURE_INFO}


RECOMMENDED_ACTION = {
    "CRITICAL": "Immediate bedside review by the critical care team. Prepare for escalation / ICU transfer.",
    "HIGH_RISK": "Urgent clinician review within 1 hour. Increase observation frequency.",
    "MONITORING": "Continue monitoring; repeat observations within 4 hours.",
    "STABLE": "Routine monitoring.",
}


def _ai_analysis(patient, r, importances):
    risk = risk_map(r["risk_level"])
    attributions = []
    for key, pct in sorted(importances.items(), key=lambda kv: -kv[1]):
        label, normal, lo, hi, unit = FEATURE_INFO.get(key, (key, "—", 0, 1e9, ""))
        value = r.get(key)
        if value is None:
            shown, direction = "not measured", "NORMAL"
        else:
            shown = f"{_f_to_c(value)} °C" if key == "temperature" else f"{value:g} {unit}"
            direction = "NORMAL" if lo <= float(value) <= hi or key == "age" else "ELEVATES_RISK"
        attributions.append({"feature": label, "clinicalValue": shown, "normalRange": normal,
                             "importancePercent": round(float(pct), 1), "impactDirection": direction})
    rationale = r.get("clinical_reasoning") or "Random Forest prediction from the latest recorded vitals."
    if r.get("news2_score") is not None:
        rationale += (f" NEWS2 = {r['news2_score']} ({r['news2_risk']})"
                      + ("" if r.get("news2_complete") else ", partial — some vitals not measured") + ".")
    if r.get("imputed_features"):
        rationale += f" Not measured (model used typical values): {r['imputed_features'].replace(',', ', ')}."
    return {
        "patientId": patient["patient_id"], "patientName": patient["name"],
        "predictedCondition": r.get("condition") or "Not assessed",
        "riskLevel": risk,
        "confidence": round((r.get("model_confidence") or 0) * 100, 1),
        "assignedDoctor": r.get("doctor_name") or "Unassigned",
        "department": r.get("department") or "Unassigned",
        "analysisTimestamp": to_local(r.get("created_at")),
        "modelIdentifier": "Random Forest Clinical Classifier (250 trees)",
        "recommendedAction": RECOMMENDED_ACTION[risk],
        "featureAttributions": attributions,
        "clinicalRationale": rationale,
        "news2Score": r.get("news2_score"), "news2Risk": r.get("news2_risk"),
    }


def _trend_history(conn, pid):
    """Trend series for the charts: one point per minute over the last hour
    (the ESP32 sends every 2 s, so raw readings would cover under a minute).
    Falls back to the last readings when there is less than 3 minutes of data."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM readings WHERE patient_id=? AND created_at >= datetime('now', ?) ORDER BY id",
        (pid, f"-{TREND_MINUTES} minutes"))]
    per_minute = {}
    for r in rows:
        per_minute[(r.get("created_at") or "")[:16]] = r   # keep the last reading of each minute
    if len(per_minute) >= 3:
        return list(per_minute.values()), "minute"
    if rows:   # under 3 minutes of data: show the last hour's raw readings
        return rows[-HISTORY_POINTS:], "reading"
    recent = [dict(r) for r in conn.execute(
        "SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT ?", (pid, HISTORY_POINTS))][::-1]
    return recent, "reading"


def _trend_point(r, resolution="minute"):
    t = to_local(r.get("created_at"), "%H:%M" if resolution == "minute" else "%H:%M:%S")
    return {
        "time": t,
        # None = not measured -> a gap in the chart, not a drop to 0
        "heartRate": r.get("heart_rate"),
        "spO2": r.get("spo2"),
        "temperature": _f_to_c(r.get("temperature")),
        "respiratoryRate": r.get("respiratory_rate"),
        "systolicBP": r.get("blood_pressure_systolic"),
        "diastolicBP": r.get("blood_pressure_diastolic"),
        "deteriorationIndex": r.get("deterioration_score") or 0,
    }


def _first_measured(history):
    """Baseline = earliest MEASURED value of each vital in the window (a reading
    taken with no finger on the sensor must not become a baseline of 0)."""
    out = {}
    for key in ("heart_rate", "spo2", "temperature", "respiratory_rate",
                "blood_pressure_systolic", "blood_pressure_diastolic"):
        out[key] = next((r.get(key) for r in history if r.get(key) is not None), None)
    return out


def _values(r):
    sbp, dbp = r.get("blood_pressure_systolic"), r.get("blood_pressure_diastolic")
    return {
        "heartRate": r.get("heart_rate") or 0,
        "spO2": r.get("spo2") or 0,
        "temperature": _f_to_c(r.get("temperature")) or 0,
        "respRate": r.get("respiratory_rate") or 0,
        "bloodPressure": f"{sbp:g}/{dbp:g} mmHg" if sbp and dbp else "not measured",
    }


def _explainable(patient, history, det, risk):
    base, cur = _first_measured(history), history[-1]
    factors = []
    for key, label, unit, lo, hi in (
        ("heart_rate", "Heart Rate", "BPM", 60, 100), ("spo2", "SpO₂", "%", 95, 100),
        ("temperature", "Temperature", "°C", 36.1, 37.8), ("respiratory_rate", "Respiratory Rate", "/min", 12, 20),
        ("blood_pressure_systolic", "Systolic BP", "mmHg", 100, 140),
    ):
        b, c = base.get(key), cur.get(key)
        if c is None:
            continue
        if key == "temperature":
            b, c = _f_to_c(b), _f_to_c(c)
        delta = f"{c - b:+.1f} {unit}" if b is not None else "—"
        far = c < lo * 0.9 or c > hi * 1.15
        severity = "NORMAL" if lo <= c <= hi else ("CRITICAL" if far else "MODERATE")
        factors.append({"parameter": label, "baseline": f"{b} {unit}" if b is not None else "—",
                        "current": f"{c} {unit}", "delta": delta, "severity": severity,
                        "description": f"Normal range {lo}-{hi} {unit}"})
    abnormal_since = None
    for r in reversed(history):
        if risk_map(r.get("risk_level")) in ("HIGH_RISK", "CRITICAL"):
            abnormal_since = r.get("created_at")
        else:
            break
    abnormal_minutes = 0
    if abnormal_since:
        elapsed = _seconds_since(abnormal_since)
        if elapsed is not None:
            abnormal_minutes = int(elapsed // 60)
    return {
        "patientId": patient["patient_id"], "patientName": patient["name"],
        "riskLevel": risk, "deteriorationScore": det["score"],
        "reasons": det["reasons"] or ["No abnormal change detected"],
        "factors": factors,
        "aiAttributionNotes": cur.get("clinical_reasoning") or "",
        "abnormalDurationMinutes": abnormal_minutes,
        "backendEndpoint": f"GET /api/v1/dashboard/state ({patient['patient_id']})",
    }


@router.get("/dashboard/state")
def dashboard_state():
    importances = _importances()
    state: dict[str, Any] = {
        "patients": [],
        "liveSensors": {},
        "clinicalInputs": {},
        "aiAnalysis": {},
        "deterioration": {},
        "explainableRisk": {},
        "alerts": [],
    }

    with get_connection() as conn:
        patients = [dict(p) for p in conn.execute("SELECT * FROM patients ORDER BY created_at DESC")]
        for p in patients:
            pid = p["patient_id"]
            latest = conn.execute("SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
            latest = dict(latest) if latest else None
            hw = conn.execute("SELECT * FROM readings WHERE patient_id=? AND source='hardware' ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
            manual = conn.execute("SELECT * FROM readings WHERE patient_id=? AND source!='hardware' ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
            history, resolution = _trend_history(conn, pid)

            obj = patient_obj(p, latest)
            obj["lastUpdated"] = to_local(obj["lastUpdated"])
            obj["admissionDate"] = to_local(obj["admissionDate"])
            obj["doctorId"] = obj["assignedDoctor"]
            state["patients"].append(obj)

            if latest:
                src = dict(hw) if hw and _is_fresh(hw["created_at"]) else latest
                state["liveSensors"][pid] = {
                    "patientId": pid,
                    "deviceId": p.get("device_id") or (dict(hw)["device_id"] if hw else None) or "",
                    "heartRate": src.get("heart_rate") or 0,      # 0 = not measured
                    "spO2": src.get("spo2") or 0,
                    "temperature": _f_to_c(src.get("temperature")) or 0,
                    "ecgLead": "Lead II", "ecgSampleRateHz": 250, "ecgRhythm": "Sinus Rhythm",
                    "motionStatus": "FALL_EVENT" if src.get("fall_detected") else "RESTING",
                    "fallDetected": bool(src.get("fall_detected")),
                    "deviceStatus": "ONLINE" if hw and _is_fresh(hw["created_at"]) else "DISCONNECTED",
                    "batteryLevel": 100, "signalStrengthDbm": -55, "latencyMs": 0,
                    "lastUpdated": to_local(src.get("created_at")),
                }
                state["aiAnalysis"][pid] = _ai_analysis(p, latest, importances)

                det = calculate_deterioration(pid, latest, exclude_reading_id=latest["id"])
                risk = risk_map(latest["risk_level"])
                velocity = ("RAPID" if det["score"] >= 60 else "MODERATE" if det["score"] >= 30
                            else "SLOW" if det["score"] >= 10 else "STEADY")
                state["deterioration"][pid] = {
                    "patientId": pid, "patientName": p["name"],
                    "deteriorationScore": det["score"],
                    "status": _status_from_trend(det["trend"], risk),
                    "historicalTrends": [_trend_point(r, resolution) for r in history],
                    "trendResolution": resolution,
                    "flaggedReasons": det["reasons"],
                    "lastCalculated": to_local(latest.get("created_at")),
                    "deteriorationVelocity": velocity,
                    "baselineValues": _values(_first_measured(history)),
                    "currentValues": _values(latest),
                }
                state["explainableRisk"][pid] = _explainable(p, history, det, risk)

            if manual:
                m = dict(manual)
                sbp, dbp = m.get("blood_pressure_systolic") or 0, m.get("blood_pressure_diastolic") or 0
                state["clinicalInputs"][pid] = {
                    "patientId": pid, "patientAge": m.get("age") or p["age"],
                    "respiratoryRate": m.get("respiratory_rate") or 0,
                    "systolicBP": sbp, "diastolicBP": dbp,
                    "map": round(dbp + (sbp - dbp) / 3) if sbp and dbp else 0,
                    "avpuConsciousness": m.get("avpu") or "Alert",
                    "supplementalO2LMin": m.get("supplemental_o2") or 0,
                    "recordedBy": m.get("recorded_by") or "—",
                    "timestamp": to_local(m.get("created_at")),
                    "clinicalNotes": m.get("clinical_notes") or "",
                }

        alert_rows = conn.execute(
            "SELECT r.*, p.name AS patient_name, p.ward, p.room FROM readings r "
            "LEFT JOIN patients p ON r.patient_id = p.patient_id "
            "WHERE (r.risk_level IN ('HIGH','CRITICAL','EMERGENCY') OR r.fall_detected=1 OR r.news2_score >= 7) "
            "AND COALESCE(r.alert_status,'') != 'SUPPRESSED_DUPLICATE' "
            "ORDER BY r.id DESC LIMIT 50").fetchall()
        ack_today = conn.execute(
            "SELECT COUNT(*) c FROM readings WHERE alert_status='ACKNOWLEDGED' "
            "AND date(acknowledged_at)=date('now')").fetchone()["c"]
        devices_online = conn.execute(
            "SELECT COUNT(DISTINCT device_id) c FROM readings WHERE source='hardware' "
            "AND created_at >= datetime('now', ?)", (f"-{ONLINE_SECONDS} seconds",)).fetchone()["c"]
        devices_total = conn.execute(
            "SELECT COUNT(DISTINCT device_id) c FROM readings WHERE source='hardware'").fetchone()["c"]

    for a in alert_rows:
        a = dict(a)
        status = a.get("alert_status") or "PENDING"
        if status not in ("PENDING", "SENT", "COOLDOWN", "ACKNOWLEDGED"):
            status = "PENDING"
        reasons = []
        if a.get("fall_detected"):
            reasons.append("Fall detected")
        if a.get("news2_score") is not None:
            reasons.append(f"NEWS2 {a['news2_score']} ({a['news2_risk']})")
        reasons.append(f"AI: {a.get('condition')}")
        state["alerts"].append({
            "id": str(a["id"]), "patientId": a["patient_id"], "patientName": a.get("patient_name") or a.get("patient_id") or "Unknown",
            "ward": a.get("ward") or "Unknown", "bed": a.get("room") or "—",
            "predictedCondition": a.get("condition") or "Unknown",
            "riskLevel": risk_map(a.get("risk_level")),
            "deteriorationScore": a.get("deterioration_score") or 0,
            "alertReason": " · ".join(reasons),
            "assignedDoctor": a.get("doctor_name") or "Unassigned",
            "doctorId": a.get("doctor_name") or "",
            "emailStatus": status, "ackStatus": status,
            "timestamp": to_local(a.get("created_at")),
            "acknowledgedAt": to_local(a.get("acknowledged_at")) if a.get("acknowledged_at") else None,
            "acknowledgedBy": a.get("acknowledged_by"),
            "clinicalActionNote": a.get("acknowledgement_note"),
        })

    # Escalation directory (backend/data/vitaguard_doctors.csv)
    try:
        df = ml_service.get_doctors_df()
        state["doctors"] = []
        for _, d in df.iterrows():
            name = str(d["doctor_name"])
            state["doctors"].append({
                "id": name, "name": name, "department": str(d["department"]),
                "specialization": str(d["department"]),
                "activeCases": sum(1 for pt in state["patients"] if pt["assignedDoctor"] == name),
                "activeAlerts": sum(1 for a in state["alerts"]
                                    if a["assignedDoctor"] == name and a["ackStatus"] in ("PENDING", "SENT")),
                "email": str(d["email"]), "pager": str(d["contact_number"]),
                "onCall": True,
                "avatarInitials": "".join(w[0] for w in name.replace("Dr. ", "").split()[:2]).upper(),
            })
    except Exception:
        state["doctors"] = []

    # Metrics count PATIENTS by their latest risk (not every reading)
    risks = [pt["currentRisk"] for pt in state["patients"]]
    state["metrics"] = {
        "totalPatients": len(risks),
        "stablePatients": risks.count("STABLE"),
        "monitoringRequired": risks.count("MONITORING"),
        "highRiskPatients": risks.count("HIGH_RISK"),
        "criticalPatients": risks.count("CRITICAL"),
        "activeAlerts": sum(1 for a in state["alerts"] if a["ackStatus"] in ("PENDING", "SENT")),
        "acknowledgedAlertsToday": ack_today,
        "iotNodesOnline": devices_online,
        "totalIotNodes": devices_total,
    }
    return state
