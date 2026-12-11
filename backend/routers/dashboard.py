# pyrefly: ignore[missing-import]
from fastapi import APIRouter
from database import get_connection

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

@router.get("/summary")
def summary():
    with get_connection() as conn:
        patients  = conn.execute("SELECT COUNT(*) c FROM patients").fetchone()["c"]
        readings  = conn.execute("SELECT COUNT(*) c FROM readings").fetchone()["c"]
        risks     = conn.execute("SELECT risk_level,COUNT(*) c FROM readings WHERE risk_level IS NOT NULL GROUP BY risk_level").fetchall()
        devices   = conn.execute("SELECT COUNT(DISTINCT device_id) c FROM readings WHERE source='hardware' AND created_at>=datetime('now','-5 minutes')").fetchone()["c"]
        critical  = conn.execute("SELECT COUNT(*) c FROM readings WHERE risk_level IN ('CRITICAL','EMERGENCY') AND created_at>=datetime('now','-1 hour')").fetchone()["c"]
        transfers = conn.execute("SELECT COUNT(*) c FROM hospital_transfers").fetchone()["c"]
    return {
        "patients_monitored": patients,
        "total_readings": readings,
        "risk_breakdown": {r["risk_level"]: r["c"] for r in risks},
        "active_hardware_devices": devices,
        "critical_alerts_last_hour": critical,
        "total_transfers": transfers,
        "system_status": "ACTIVE",
    }
