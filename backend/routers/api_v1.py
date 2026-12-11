"""
Frontend API v1 — unified endpoints for the React dashboard.
"""
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, BackgroundTasks, Depends
from auth import current_user, DOCTOR_OR_ADMIN, audit, user_label
from database import get_connection
from clinical_alerts import calculate_deterioration, process_alert
import ml_service
import hospital_transfer_service
from news2 import calculate_news2, f_to_c

router = APIRouter(prefix="/api/v1", tags=["frontend"])

def risk_map(v):
    v = (v or "STABLE").upper()
    if v in {"HIGH", "HIGH_RISK"}: return "HIGH_RISK"
    if v in {"EMERGENCY", "CRITICAL"}: return "CRITICAL"
    if v in {"MONITOR", "MONITORING"}: return "MONITORING"
    return "STABLE"

def patient_obj(row, latest=None):
    return {
        "id":               row["patient_id"],
        "name":             row["name"],
        "age":              row["age"],
        "gender":           row["gender"] or "Other",
        "mrn":              row["patient_id"],
        "ward":             row["ward"] or "Unassigned",
        "bed":              row["room"] or "—",
        "currentRisk":      risk_map(latest["risk_level"] if latest else None),
        "currentStatus":    "CRITICAL" if latest and risk_map(latest["risk_level"]) == "CRITICAL" else "STABLE",
        "assignedDoctor":   latest["doctor_name"] if latest and latest["doctor_name"] else "Unassigned",
        "department":       latest["department"] if latest and latest["department"] else "Unassigned",
        "admissionDate":    row["created_at"],
        "primaryDiagnosis": latest["condition"] if latest and latest["condition"] else "Not assessed",
        "lastUpdated":      latest["created_at"] if latest else row["created_at"],
        "pairedDeviceId":   row["device_id"] if "device_id" in row.keys() else None,
    }

@router.get("/overview/metrics")
def overview_metrics():
    with get_connection() as conn:
        patients  = conn.execute("SELECT COUNT(*) c FROM patients").fetchone()["c"]
        risks     = conn.execute("SELECT risk_level, COUNT(*) c FROM readings GROUP BY risk_level").fetchall()
        active    = conn.execute("SELECT COUNT(*) c FROM readings WHERE alert_status IN ('PENDING','SENT')").fetchone()["c"]
        ack_today = conn.execute("SELECT COUNT(*) c FROM readings WHERE alert_status='ACKNOWLEDGED' AND date(acknowledged_at)=date('now')").fetchone()["c"]
        devices   = conn.execute("SELECT COUNT(DISTINCT device_id) c FROM readings WHERE source='hardware' AND created_at>=datetime('now','-5 minutes')").fetchone()["c"]
        transfers = conn.execute("SELECT COUNT(*) c FROM hospital_transfers").fetchone()["c"]
    counts = {risk_map(r["risk_level"]): r["c"] for r in risks}
    return {
        "totalPatients":           patients,
        "stablePatients":          counts.get("STABLE", 0),
        "monitoringRequired":      counts.get("MONITORING", 0),
        "highRiskPatients":        counts.get("HIGH_RISK", 0),
        "criticalPatients":        counts.get("CRITICAL", 0),
        "activeAlerts":            active,
        "acknowledgedAlertsToday": ack_today,
        "iotNodesOnline":          devices,
        "totalTransfers":          transfers,
    }

@router.get("/patients")
def patients(risk: str | None = None, q: str | None = None):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM patients ORDER BY created_at DESC").fetchall()
        out = []
        for p in rows:
            latest = conn.execute(
                "SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT 1",
                (p["patient_id"],)).fetchone()
            obj = patient_obj(p, latest)
            if risk and risk != "ALL" and obj["currentRisk"] != risk: continue
            if q and q.lower() not in " ".join(str(v) for v in obj.values()).lower(): continue
            out.append(obj)
    return out

@router.post("/patients")
def admit_patient(data: dict, user: dict = Depends(current_user)):
    pid    = data.get("patient_id") or data.get("id") or f"PT-{datetime.now(timezone.utc).strftime('%H%M%S')}"
    name   = data.get("name") or "New Patient"
    age    = int(data.get("age") or 45)
    gender = data.get("gender") or "Other"
    ward   = data.get("ward") or "General Ward"
    room   = data.get("room") or data.get("bed") or "Bed 1"
    device = data.get("device_id") or data.get("pairedDeviceId")
    with get_connection() as conn:
        if device:
            conn.execute("UPDATE patients SET device_id=NULL WHERE device_id=? AND patient_id!=?", (device, pid))
        conn.execute("""
            INSERT INTO patients (patient_id, name, age, gender, ward, room, device_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(patient_id) DO UPDATE SET
                name=excluded.name, age=excluded.age, gender=excluded.gender,
                ward=excluded.ward, room=excluded.room,
                device_id=COALESCE(excluded.device_id, patients.device_id)""",
            (pid, name, age, gender, ward, room, device))
        p = conn.execute("SELECT * FROM patients WHERE patient_id=?", (pid,)).fetchone()
    audit(user, "PATIENT_ADMITTED", pid, f"name={name}, ward={ward}, bed={room}, device={device or '-'}")
    return patient_obj(p, None)

@router.get("/patients/{patient_id}")
def get_patient(patient_id: str):
    with get_connection() as conn:
        p = conn.execute("SELECT * FROM patients WHERE patient_id=?", (patient_id,)).fetchone()
        if not p: raise HTTPException(404, "Patient not found")
        latest = conn.execute(
            "SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT 1",
            (patient_id,)).fetchone()
    return patient_obj(p, latest)

@router.get("/sensors/live/{patient_id}")
def live_sensors(patient_id: str):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT 1",
            (patient_id,)).fetchone()
    if not row: raise HTTPException(404, "No readings found")
    r = dict(row)
    temp_f = r.get("temperature")
    temp_c = None
    if temp_f:
        try:
            temp_c = round((float(temp_f) - 32) * 5 / 9, 1)
        except (TypeError, ValueError):
            temp_c = None
    return {
        "heartRate":    r.get("heart_rate"),
        "spO2":         r.get("spo2"),
        "temperature_c":temp_c,
        "temperature_f":temp_f,
        "ecg":          r.get("ecg_raw"),
        "fallDetected": bool(r.get("fall_detected")),
        "condition":    r.get("condition"),
        "riskLevel":    risk_map(r.get("risk_level")),
        "deviceStatus": "ONLINE" if r.get("source") == "hardware" else "MANUAL",
        "timestamp":    r.get("created_at"),
        "news2Score":   r.get("news2_score"),
        "news2Risk":    r.get("news2_risk"),
        "news2Complete":bool(r.get("news2_complete")),
        "deteriorationScore": r.get("deterioration_score"),
        "notMeasured":  [f for f in (r.get("imputed_features") or "").split(",") if f],
    }

@router.get("/deterioration/{patient_id}")
def deterioration(patient_id: str):
    with get_connection() as conn:
        latest = conn.execute(
            "SELECT * FROM readings WHERE patient_id=? ORDER BY id DESC LIMIT 1",
            (patient_id,)).fetchone()
    if not latest:
        return {"deteriorationScore": 0, "status": "NO_DATA", "flaggedReasons": []}
    result = calculate_deterioration(patient_id, dict(latest))
    return {
        "deteriorationScore": result["score"],
        "status":             result["trend"],
        "flaggedReasons":     result["reasons"],
    }

@router.get("/alerts")
def get_alerts():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT r.*, p.name as patientName, p.ward, p.room as bed "
            "FROM readings r LEFT JOIN patients p ON r.patient_id=p.patient_id "
            "WHERE (r.risk_level IN ('HIGH','CRITICAL','EMERGENCY') OR r.fall_detected=1) "
            "AND COALESCE(r.alert_status,'') != 'SUPPRESSED_DUPLICATE' "
            "ORDER BY r.id DESC LIMIT 50").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        out.append({
            "id":                 str(d["id"]),
            "patientName":        d.get("patientName") or d.get("patient_id"),
            "ward":               d.get("ward") or "Unknown",
            "bed":                d.get("bed") or "—",
            "riskLevel":          risk_map(d.get("risk_level")),
            "predictedCondition": d.get("condition") or "Unknown",
            "assignedDoctor":     d.get("doctor_name") or "Unassigned",
            "deteriorationScore": d.get("deterioration_score") or 0,
            "emailStatus":        d.get("alert_status") or "PENDING",
            "timestamp":          d.get("created_at"),
            "fallDetected":       bool(d.get("fall_detected")),
            "news2Score":         d.get("news2_score"),
            "news2Risk":          d.get("news2_risk"),
        })
    return out

@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: str, data: dict | None = None, user: dict = Depends(current_user)):
    """Records WHO acknowledged (the logged-in user, not a name typed in the form)."""
    note = ((data or {}).get("notes") or "").strip()[:500]
    try:
        reading_id = int(alert_id)
    except ValueError:
        raise HTTPException(404, "Alert not found")
    with get_connection() as conn:
        row = conn.execute("SELECT patient_id FROM readings WHERE id=?", (reading_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Alert not found")
        conn.execute(
            "UPDATE readings SET alert_status='ACKNOWLEDGED', acknowledged_at=?, acknowledged_by=?, "
            "acknowledgement_note=? WHERE id=?",
            (datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"), user_label(user), note or None, reading_id))
    audit(user, "ALERT_ACKNOWLEDGED", f"alert {reading_id} / {row['patient_id']}", note)
    return {"status": "acknowledged", "alert_id": alert_id, "acknowledged_by": user_label(user)}

@router.get("/hospitals/nearby")
def nearby_hospitals(condition: str | None = None):
    return hospital_transfer_service.find_matching_hospitals(condition)

@router.post("/transfers/escalate")
def escalate_transfer(data: dict, user: dict = Depends(DOCTOR_OR_ADMIN)):
    try:
        result = hospital_transfer_service.create_transfer_escalation(
            patient_id          = data["patient_id"],
            target_hospital_id  = data["target_hospital_id"],
            required_treatment  = data["required_treatment"],
            justification_notes = data.get("justification_notes", ""),
            attending_physician = user_label(user),
            transport_mode      = data.get("transport_mode", "Level-1 Critical Care Ambulance (ALS)"),
        )
        audit(user, "TRANSFER_REQUESTED", data["patient_id"], f"to={data['target_hospital_id']}")
        return {"success": True, **result}
    except Exception as e:
        raise HTTPException(400, str(e))

@router.get("/transfers")
def get_transfers():
    return hospital_transfer_service.list_recent_transfers()

@router.post("/predict")
def predict(data: dict, background_tasks: BackgroundTasks, user: dict = Depends(current_user)):
    patient_id = data.get("patient_id")
    vitals = {
        "age":                      int(data.get("age", 45)),
        "heart_rate":               float(data.get("heart_rate", 75)),
        "spo2":                     float(data.get("spo2", 98)),
        "temperature":              float(data.get("temperature", 98.6)),
        "respiratory_rate":         float(data.get("respiratory_rate", 16)),
        "blood_pressure_systolic":  float(data.get("blood_pressure_systolic", 120)),
        "blood_pressure_diastolic": float(data.get("blood_pressure_diastolic", 80)),
    }
    try:
        pred = ml_service.predict_risk(vitals, patient_id=patient_id)
    except Exception as e:
        raise HTTPException(500, f"Prediction error: {e}")
    news = calculate_news2(
        respiratory_rate=vitals["respiratory_rate"], spo2=vitals["spo2"],
        systolic_bp=vitals["blood_pressure_systolic"], heart_rate=vitals["heart_rate"],
        temperature_c=f_to_c(vitals["temperature"]))

    with get_connection() as conn:
        cur = conn.execute("""
            INSERT INTO readings (
                patient_id, source, age, heart_rate, spo2, temperature,
                respiratory_rate, blood_pressure_systolic, blood_pressure_diastolic,
                condition, risk_level, doctor_name, department, doctor_contact, doctor_email,
                news2_score, news2_risk, news2_complete
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (patient_id, data.get("source", "manual"),
             data.get("age", 45), data.get("heart_rate", 75),
             data.get("spo2", 98), data.get("temperature", 98.6),
             data.get("respiratory_rate", 16),
             data.get("blood_pressure_systolic", 120),
             data.get("blood_pressure_diastolic", 80),
             pred["condition"], pred["risk_level"],
             pred["doctor_name"], pred["department"],
             pred["doctor_contact"], pred["doctor_email"],
             news["score"], news["risk"], int(news["complete"])))
        reading_id = cur.lastrowid

    if reading_id is not None and pred["risk_level"] in ("HIGH", "CRITICAL", "EMERGENCY"):
        background_tasks.add_task(process_alert, reading_id)

    return {
        "reading_id": reading_id,
        "condition":  pred["condition"],
        "risk_level": pred["risk_level"],
        "doctor_name":pred["doctor_name"],
        "department": pred["department"],
        "model_confidence": pred.get("model_confidence"),
        "news2_score": news["score"],
        "news2_risk":  news["risk"],
        "news2_clinical_response": news["clinical_response"],
    }