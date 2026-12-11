"""Manual vitals entry, dashboard state, acknowledgement, IST times."""


VITALS = {"patientId": "PT-1", "heartRate": 128, "spO2": 90, "temperature": 39.2,
          "respiratoryRate": 26, "systolicBP": 95, "diastolicBP": 60,
          "avpuConsciousness": "Alert", "supplementalO2LMin": 2, "recordedBy": "Typed Name"}


def test_vitals_entry_saved_and_returned(client, nurse, patient):
    r = client.post("/api/v1/vitals/clinical-entry", headers=nurse, json=VITALS)
    assert r.status_code == 200, r.text
    assert r.json()["news2_score"] >= 7
    state = client.get("/api/v1/dashboard/state", headers=nurse).json()
    ci = state["clinicalInputs"]["PT-1"]
    assert ci["respiratoryRate"] == 26 and ci["supplementalO2LMin"] == 2
    assert ci["recordedBy"] == "Asha Nurse (nurse)"          # from the login, not the form
    assert state["liveSensors"]["PT-1"]["heartRate"] == 128
    assert state["aiAnalysis"]["PT-1"]["predictedCondition"]


def test_vitals_for_unknown_patient_rejected(client, nurse):
    assert client.post("/api/v1/vitals/clinical-entry", headers=nurse,
                       json={**VITALS, "patientId": "NOPE"}).status_code == 404


def test_acknowledge_records_logged_in_user(client, nurse, patient):
    client.post("/api/v1/vitals/clinical-entry", headers=nurse, json=VITALS)
    alert = client.get("/api/v1/dashboard/state", headers=nurse).json()["alerts"][0]
    r = client.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=nurse, json={"notes": "seen at bedside"})
    assert r.json()["acknowledged_by"] == "Asha Nurse (nurse)"
    alert = client.get("/api/v1/dashboard/state", headers=nurse).json()["alerts"][0]
    assert alert["ackStatus"] == "ACKNOWLEDGED" and alert["clinicalActionNote"] == "seen at bedside"


def test_times_shown_in_ist(client, nurse, patient):
    client.post("/api/v1/vitals/clinical-entry", headers=nurse, json=VITALS)
    state = client.get("/api/v1/dashboard/state", headers=nurse).json()
    assert state["clinicalInputs"]["PT-1"]["timestamp"].endswith("IST")
    assert state["patients"][0]["lastUpdated"].endswith("IST")


def test_metrics_count_patients_not_readings(client, nurse, patient):
    for _ in range(3):
        client.post("/api/v1/vitals/clinical-entry", headers=nurse, json=VITALS)
    m = client.get("/api/v1/dashboard/state", headers=nurse).json()["metrics"]
    assert m["totalPatients"] == 1


def test_timeutil():
    from timeutil import to_local
    assert to_local("2026-10-27 19:34:12") == "2026-10-28 01:04:12 IST"
    assert to_local(None) == ""


def test_one_tap_email_acknowledge(client, nurse, patient):
    import database
    client.post("/api/v1/vitals/clinical-entry", headers=nurse, json=VITALS)
    alert = client.get("/api/v1/dashboard/state", headers=nurse).json()["alerts"][0]
    reading_id = int(alert["id"])
    with database.get_connection() as conn:
        token = conn.execute("SELECT escalation_token FROM readings WHERE id=?", (reading_id,)).fetchone()["escalation_token"]
    assert token

    bad = client.get(f"/api/alerts/acknowledge/{reading_id}?token=wrong-token")
    assert bad.status_code == 400

    ok = client.get(f"/api/alerts/acknowledge/{reading_id}?token={token}")
    assert ok.status_code == 200
    assert "Alert Acknowledged" in ok.text

    again = client.get(f"/api/alerts/acknowledge/{reading_id}?token={token}")
    assert again.status_code == 200
    assert "Already Acknowledged" in again.text

    updated = client.get("/api/v1/dashboard/state", headers=nurse).json()["alerts"][0]
    assert updated["ackStatus"] == "ACKNOWLEDGED"
    assert updated["acknowledgedBy"] == "doctor-email-link"
