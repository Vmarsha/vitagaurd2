"""
Shared test setup. Every test gets its own empty database and no real emails
are sent. Run from the backend folder:   pytest
"""
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

# Must be set before the app is imported (backend/.env never overrides these)
os.environ["AUTH_ENABLED"] = "true"
os.environ["JWT_SECRET"] = "test-secret-key-for-pytest-only-0123456789"
os.environ["DEVICE_API_KEY"] = ""
os.environ["ALERT_COOLDOWN_SECONDS"] = "300"
os.environ["SMTP_HOST"] = ""            # email "not configured" in tests

from fastapi.testclient import TestClient  # noqa: E402

import auth  # noqa: E402
import clinical_alerts  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
from routers import hardware  # noqa: E402


@pytest.fixture
def sent_emails(monkeypatch):
    """Captures alert emails instead of sending them."""
    sent = []

    def _fake_send(to, subject, body, *args, **kwargs):
        sent.append({"to": to, "subject": subject, "body": body})
        return {"sent": True, "reason": "test"}

    monkeypatch.setattr(clinical_alerts, "send_alert_email", _fake_send)
    return sent


@pytest.fixture
def client(tmp_path, monkeypatch, sent_emails):
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    auth._failed.clear()
    hardware._latest_by_device.clear()
    hardware._ecg_by_device.clear()
    with TestClient(main.app) as c:
        yield c


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client):
    r = client.post("/api/auth/setup", json={"username": "admin", "full_name": "Test Admin", "password": "adminpass1"})
    assert r.status_code == 200, r.text
    return _headers(r.json()["token"])


def make_user(client, admin_headers, username, role, full_name=None):
    r = client.post("/api/auth/users", headers=admin_headers, json={
        "username": username, "full_name": full_name or username.title(), "password": "password123", "role": role})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/login", json={"username": username, "password": "password123"})
    assert r.status_code == 200, r.text
    return _headers(r.json()["token"])


@pytest.fixture
def nurse(client, admin):
    return make_user(client, admin, "nurse1", "nurse", "Asha Nurse")


@pytest.fixture
def doctor(client, admin):
    return make_user(client, admin, "doctor1", "doctor", "Dr. Test")


@pytest.fixture
def patient(client, nurse):
    r = client.post("/api/v1/patients", headers=nurse,
                    json={"patient_id": "PT-1", "name": "Test Patient", "age": 40, "gender": "Male", "device_id": "ESP32-001"})
    assert r.status_code == 200, r.text
    return "PT-1"
