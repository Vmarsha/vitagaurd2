from datetime import datetime, timezone
# pyrefly: ignore[missing-import]
from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends
from auth import current_user, DOCTOR_OR_ADMIN, audit, user_label
from database import get_connection
from schemas import VitalsInput, PredictionOut
import ml_service
from news2 import calculate_news2, f_to_c
from clinical_alerts import process_alert

router = APIRouter(prefix="/api", tags=["prediction"])

@router.post("/predict", response_model=PredictionOut)
def predict(vitals: VitalsInput, background_tasks: BackgroundTasks):
    result = ml_service.predict_risk(vitals.model_dump(), patient_id=vitals.patient_id)
    news = calculate_news2(
        respiratory_rate=vitals.respiratory_rate, spo2=vitals.spo2,
        systolic_bp=vitals.blood_pressure_systolic, heart_rate=vitals.heart_rate,
        temperature_c=f_to_c(vitals.temperature))
    if vitals.doctor_name:  result["doctor_name"]  = vitals.doctor_name
    if vitals.doctor_email: result["doctor_email"] = vitals.doctor_email
    with get_connection() as conn:
        cur = conn.execute("""
            INSERT INTO readings (
                patient_id,source,device_id,age,heart_rate,spo2,temperature,
                respiratory_rate,blood_pressure_systolic,blood_pressure_diastolic,
                ecg_raw,fall_detected,condition,risk_level,
                doctor_name,department,doctor_contact,doctor_email,
                news2_score,news2_risk,news2_complete
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (vitals.patient_id,vitals.source,vitals.device_id,vitals.age,
             vitals.heart_rate,vitals.spo2,vitals.temperature,
             vitals.respiratory_rate,vitals.blood_pressure_systolic,
             vitals.blood_pressure_diastolic,vitals.ecg_raw,
             int(vitals.fall_detected),result["condition"],result["risk_level"],
             result["doctor_name"],result["department"],
             result["doctor_contact"],result["doctor_email"],
             news["score"],news["risk"],int(news["complete"])))
        reading_id = cur.lastrowid
    if reading_id is not None and (result["risk_level"] in ("HIGH", "CRITICAL", "EMERGENCY") or vitals.fall_detected):
        background_tasks.add_task(process_alert, reading_id)
    return {"reading_id": reading_id, **result, "news2": news}

@router.get("/readings")
def list_readings(limit: int = 50):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM readings ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]

@router.get("/readings/{reading_id}")
def get_reading(reading_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM readings WHERE id=?", (reading_id,)).fetchone()
    return dict(row) if row else {}

@router.post("/readings/{reading_id}/acknowledge")
def acknowledge(reading_id: int, user: dict = Depends(current_user)):
    with get_connection() as conn:
        row = conn.execute("SELECT id FROM readings WHERE id=?", (reading_id,)).fetchone()
        if not row: raise HTTPException(404, "Reading not found")
        conn.execute("UPDATE readings SET alert_status='ACKNOWLEDGED',acknowledged_at=?,acknowledged_by=? WHERE id=?",
                     (datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"), user_label(user), reading_id))
    audit(user, "ALERT_ACKNOWLEDGED", f"alert {reading_id}")
    return {"status": "acknowledged", "reading_id": reading_id}

@router.post("/readings/{reading_id}/resend-alert")
def resend_alert(reading_id: int, user: dict = Depends(DOCTOR_OR_ADMIN)):
    audit(user, "ALERT_RESENT", f"alert {reading_id}")
    result = process_alert(reading_id, force=True)
    if result.get("status") == "missing": raise HTTPException(404, "Reading not found")
    return result

@router.get("/patients/{patient_id}/deterioration")
def deterioration(patient_id: str, limit: int = 20):
    from clinical_alerts import calculate_deterioration
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT ?",
            (patient_id, min(max(limit,1),100))).fetchall()
    if not rows: raise HTTPException(404, "No readings found")
    history = [dict(r) for r in reversed(rows)]
    latest  = history[-1]
    analysis = calculate_deterioration(patient_id, latest, exclude_reading_id=latest["id"])
    return {"patient_id": patient_id, "latest": latest, "analysis": analysis, "history": history}
