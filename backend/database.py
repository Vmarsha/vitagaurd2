"""
SQLite persistence layer for VitaGuard.
Replaces the original app's scattered CSV files with one queryable database
so patient history, live hardware readings, and escalations all persist
across restarts.
"""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# DB_PATH can be overridden (Docker volume, tests)
DB_PATH = Path(os.getenv("DB_PATH", Path(__file__).parent / "vitaguard.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    patient_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    age          INTEGER NOT NULL,
    gender       TEXT,
    ward         TEXT,
    room         TEXT,
    created_at   TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS readings (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id               TEXT,
    source                   TEXT NOT NULL DEFAULT 'manual',   -- 'manual' | 'hardware'
    device_id                TEXT,
    age                      INTEGER,
    heart_rate                REAL,
    spo2                      REAL,
    temperature               REAL,
    respiratory_rate          REAL,
    blood_pressure_systolic   REAL,
    blood_pressure_diastolic  REAL,
    ecg_raw                   INTEGER,
    fall_detected             INTEGER DEFAULT 0,
    condition                 TEXT,
    risk_level                TEXT,
    doctor_name               TEXT,
    department                TEXT,
    doctor_contact             TEXT,
    doctor_email                TEXT,
    created_at                TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (patient_id) REFERENCES patients (patient_id)
);

CREATE TABLE IF NOT EXISTS hospital_transfers (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    transfer_id          TEXT UNIQUE,
    patient_id           TEXT NOT NULL,
    patient_name         TEXT NOT NULL,
    current_ward         TEXT,
    condition            TEXT NOT NULL,
    risk_level           TEXT NOT NULL,
    source_hospital      TEXT,
    target_hospital_id   TEXT NOT NULL,
    target_hospital_name TEXT NOT NULL,
    target_department    TEXT NOT NULL,
    required_treatment   TEXT NOT NULL,
    transport_mode       TEXT DEFAULT 'Level-1 Critical Care Ambulance (ALS)',
    contact_phone        TEXT,
    contact_email        TEXT,
    status               TEXT DEFAULT 'DISPATCHED',
    justification_notes  TEXT,
    attending_physician  TEXT,
    created_at           TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (patient_id) REFERENCES patients (patient_id)
);

-- Dashboard user accounts (login with roles)
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    username       TEXT UNIQUE NOT NULL,
    full_name      TEXT NOT NULL,
    role           TEXT NOT NULL CHECK (role IN ('admin', 'doctor', 'nurse')),
    password_hash  TEXT NOT NULL,
    active         INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT DEFAULT (datetime('now')),
    last_login_at  TEXT
);

-- Who did what, and when
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT DEFAULT (datetime('now')),
    username   TEXT,
    full_name  TEXT,
    role       TEXT,
    action     TEXT NOT NULL,
    target     TEXT,
    details    TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log (created_at);

CREATE INDEX IF NOT EXISTS idx_readings_patient ON readings (patient_id);
CREATE INDEX IF NOT EXISTS idx_readings_device ON readings (device_id);
CREATE INDEX IF NOT EXISTS idx_readings_created ON readings (created_at);
CREATE INDEX IF NOT EXISTS idx_transfers_patient ON hospital_transfers (patient_id);
"""


def init_db():
    with get_connection() as conn:
        conn.executescript(SCHEMA)
        # Lightweight migration for databases created by older VitaGuard versions.
        columns = {r[1] for r in conn.execute("PRAGMA table_info(readings)").fetchall()}
        migrations = {
            "deterioration_score": "ALTER TABLE readings ADD COLUMN deterioration_score REAL DEFAULT 0",
            "alert_status": "ALTER TABLE readings ADD COLUMN alert_status TEXT DEFAULT 'NOT_REQUIRED'",
            "alert_sent_at": "ALTER TABLE readings ADD COLUMN alert_sent_at TEXT",
            "acknowledged_at": "ALTER TABLE readings ADD COLUMN acknowledged_at TEXT",
            # NEWS2 clinical baseline, stored next to the ML prediction
            "news2_score": "ALTER TABLE readings ADD COLUMN news2_score INTEGER",
            "news2_risk": "ALTER TABLE readings ADD COLUMN news2_risk TEXT",
            "news2_complete": "ALTER TABLE readings ADD COLUMN news2_complete INTEGER DEFAULT 0",
            # Which ML inputs were NOT measured for this reading (comma separated)
            "imputed_features": "ALTER TABLE readings ADD COLUMN imputed_features TEXT",
            # Why an alert was / wasn't sent (cooldown, fall, etc.)
            "alert_reason": "ALTER TABLE readings ADD COLUMN alert_reason TEXT",
            # Manual vitals entry (dashboard form)
            "avpu": "ALTER TABLE readings ADD COLUMN avpu TEXT",
            "supplemental_o2": "ALTER TABLE readings ADD COLUMN supplemental_o2 REAL",
            "recorded_by": "ALTER TABLE readings ADD COLUMN recorded_by TEXT",
            "clinical_notes": "ALTER TABLE readings ADD COLUMN clinical_notes TEXT",
            # Model output details shown on the AI Analysis page
            "model_confidence": "ALTER TABLE readings ADD COLUMN model_confidence REAL",
            "clinical_reasoning": "ALTER TABLE readings ADD COLUMN clinical_reasoning TEXT",
            "wifi_rssi": "ALTER TABLE readings ADD COLUMN wifi_rssi INTEGER",
            "acknowledged_by": "ALTER TABLE readings ADD COLUMN acknowledged_by TEXT",
            "acknowledgement_note": "ALTER TABLE readings ADD COLUMN acknowledgement_note TEXT",
            # One-tap acknowledge + escalation ladder (Improvement 1)
            "escalation_level": "ALTER TABLE readings ADD COLUMN escalation_level INTEGER DEFAULT 0",
            "escalation_token": "ALTER TABLE readings ADD COLUMN escalation_token TEXT",
            # Breathing rate + signal quality from MAX30102 IR signal (Improvement 3)
            "breathing_rate": "ALTER TABLE readings ADD COLUMN breathing_rate REAL",
            "signal_quality": "ALTER TABLE readings ADD COLUMN signal_quality TEXT",
        }
        for name, statement in migrations.items():
            if name not in columns:
                conn.execute(statement)
        # Which ESP32 is attached to which patient (set from the Admit Patient window)
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(patients)").fetchall()}
        if "device_id" not in pcols:
            conn.execute("ALTER TABLE patients ADD COLUMN device_id TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_readings_alert ON readings (patient_id, alert_status, id)")
        # Old firmware stored -1 for "no reading". Convert those to NULL so they
        # are never mistaken for real (dangerously low) vitals.
        conn.execute("UPDATE readings SET heart_rate=NULL WHERE heart_rate IS NOT NULL AND heart_rate <= 0")
        conn.execute("UPDATE readings SET spo2=NULL WHERE spo2 IS NOT NULL AND spo2 <= 0")
        conn.execute("UPDATE readings SET ecg_raw=NULL WHERE ecg_raw IS NOT NULL AND ecg_raw < 0")


@contextmanager
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # Foreign keys are intentionally NOT enforced: hardware readings and
    # manual vitals entries can legitimately arrive with a patient_id that
    # hasn't been registered via /api/patients yet (e.g. a sensor node
    # streaming before admission is completed in the UI). Enforcing the FK
    # here would reject those readings instead of just recording them.
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
