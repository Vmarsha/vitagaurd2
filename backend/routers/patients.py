# pyrefly: ignore[missing-import]
from fastapi import APIRouter, HTTPException, Depends
from auth import ADMIN_ONLY, current_user, audit
from typing import List
from database import get_connection
from schemas import PatientCreate, PatientOut

router = APIRouter(prefix="/api/patients", tags=["patients"])

@router.post("", response_model=PatientOut)
def create_patient(patient: PatientCreate, user: dict = Depends(current_user)):
    with get_connection() as conn:
        if patient.device_id:  # a device can only be on one patient at a time
            conn.execute("UPDATE patients SET device_id=NULL WHERE device_id=? AND patient_id!=?",
                         (patient.device_id, patient.patient_id))
        conn.execute("""
            INSERT INTO patients (patient_id,name,age,gender,ward,room,device_id)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(patient_id) DO UPDATE SET
                name=excluded.name,age=excluded.age,gender=excluded.gender,
                ward=excluded.ward,room=excluded.room,
                device_id=COALESCE(excluded.device_id, patients.device_id)""",
            (patient.patient_id,patient.name,patient.age,
             patient.gender,patient.ward,patient.room,patient.device_id))
        row = conn.execute("SELECT * FROM patients WHERE patient_id=?",
                           (patient.patient_id,)).fetchone()
    audit(user, "PATIENT_SAVED", patient.patient_id, f"device={patient.device_id or '-'}")
    return dict(row)

@router.get("", response_model=List[PatientOut])
def list_patients():
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM patients ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]

@router.get("/{patient_id}")
def get_patient(patient_id: str):
    with get_connection() as conn:
        p = conn.execute("SELECT * FROM patients WHERE patient_id=?", (patient_id,)).fetchone()
        if not p: raise HTTPException(404, "Patient not found")
        readings = conn.execute(
            "SELECT * FROM readings WHERE patient_id=? ORDER BY created_at DESC LIMIT 30",
            (patient_id,)).fetchall()
    return {"patient": dict(p), "readings": [dict(r) for r in readings]}

@router.delete("/{patient_id}")
def delete_patient(patient_id: str, user: dict = Depends(ADMIN_ONLY)):
    # Deleting records is destructive: admins only, and it is audited.
    audit(user, "PATIENT_DELETED", patient_id)
    with get_connection() as conn:
        conn.execute("DELETE FROM patients WHERE patient_id=?", (patient_id,))
    return {"status": "deleted"}
