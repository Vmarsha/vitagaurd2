"""ESP32 ingest: missing sensors, units, falls, alert cooldown, pairing, ECG."""
import os


def ingest(client, **body):
    body.setdefault("device_id", "ESP32-001")
    return client.post("/api/hardware/ingest", json=body)


def test_missing_sensor_stored_as_null(client, nurse, patient):
    r = ingest(client, heart_rate=-1, spo2=-1, temperature=36.6, ecg_raw=-1)
    assert r.status_code == 200
    row = client.get("/api/hardware/latest/ESP32-001", headers=nurse).json()
    assert row["heart_rate"] is None and row["spo2"] is None      # never -1
    assert "heart_rate" in row["imputed_features"]
    det = client.get(f"/api/v1/deterioration/{patient}", headers=nurse).json()
    assert det["flaggedReasons"] == []                             # a dead sensor is not "abnormal"


def test_celsius_and_fahrenheit_input(client, patient):
    assert ingest(client, temperature=37.0).json()["temperature_f"] == 98.6
    assert ingest(client, temperature=101.5).json()["temperature_c"] == 38.61   # old firmware sent °F


def test_device_key_required_when_set(client, patient, monkeypatch):
    monkeypatch.setenv("DEVICE_API_KEY", "abc")
    assert ingest(client, temperature=36.6).status_code == 401
    assert client.post("/api/hardware/ingest", json={"device_id": "ESP32-001", "temperature": 36.6},
                       headers={"X-Device-Key": "abc"}).status_code == 200


def test_reading_goes_to_paired_patient(client, patient):
    # device ESP32-001 is paired with PT-1 even if the firmware sends another id
    assert ingest(client, patient_id="SOMEONE-ELSE", temperature=36.8).status_code == 200
    import database
    with database.get_connection() as conn:
        assert conn.execute("SELECT patient_id FROM readings ORDER BY id DESC").fetchone()[0] == patient


def test_alert_cooldown_and_fall(client, patient, sent_emails):
    for _ in range(8):
        ingest(client, heart_rate=145, spo2=86, temperature=39.4)
    assert len(sent_emails) == 1                    # one email, not eight
    ingest(client, heart_rate=72, spo2=98, temperature=36.8, fall_detected=True)
    assert len(sent_emails) == 2                    # a fall always alerts
    assert "FALL" in sent_emails[-1]["subject"]


def test_ecg_samples_endpoint(client, nurse, patient):
    ingest(client, temperature=36.8, ecg_samples=list(range(1000, 1500)), ecg_sample_rate=250)
    ecg = client.get("/api/hardware/ecg/ESP32-001", headers=nurse).json()
    assert ecg["streaming"] and len(ecg["samples"]) == 500
    ingest(client, temperature=36.8, ecg_leads_off=True)
    assert client.get("/api/hardware/ecg/ESP32-001", headers=nurse).json()["leads_off"] is True


def test_hardware_reads_need_login(client, patient):
    ingest(client, temperature=36.8)
    assert client.get("/api/hardware/latest/ESP32-001").status_code == 401
