"""Logins, roles and the audit log."""
from conftest import make_user


def test_health_and_status_are_public(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/status").json() == {"auth_enabled": True, "setup_required": True}


def test_dashboard_requires_login(client, admin):
    assert client.get("/api/v1/dashboard/state").status_code == 401
    assert client.get("/api/v1/dashboard/state", headers=admin).status_code == 200


def test_setup_only_once(client, admin):
    r = client.post("/api/auth/setup", json={"username": "other", "full_name": "Other", "password": "password123"})
    assert r.status_code == 409
    assert client.get("/api/auth/status").json()["setup_required"] is False


def test_wrong_password_and_lockout(client, admin):
    codes = [client.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


def test_invalid_token_rejected(client, admin):
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_nurse_permissions(client, admin, nurse):
    assert client.get("/api/auth/users", headers=nurse).status_code == 403          # no user admin
    assert client.get("/api/auth/audit", headers=nurse).status_code == 403          # no audit log
    assert client.post("/api/v1/transfers/escalate", headers=nurse, json={}).status_code == 403
    assert client.delete("/api/patients/PT-1", headers=nurse).status_code == 403


def test_doctor_can_request_transfer_but_not_manage_users(client, admin, doctor):
    assert client.get("/api/auth/users", headers=doctor).status_code == 403
    # passes the role check (fails later only because the body is empty)
    assert client.post("/api/v1/transfers/escalate", headers=doctor, json={}).status_code == 400


def test_disabled_user_cannot_use_old_token(client, admin):
    nurse = make_user(client, admin, "temp", "nurse")
    users = client.get("/api/auth/users", headers=admin).json()
    uid = next(u["id"] for u in users if u["username"] == "temp")
    assert client.patch(f"/api/auth/users/{uid}", headers=admin, json={"active": False}).status_code == 200
    assert client.get("/api/v1/dashboard/state", headers=nurse).status_code == 401


def test_cannot_disable_last_admin(client, admin):
    assert client.patch("/api/auth/users/1", headers=admin, json={"active": False}).status_code == 400


def test_audit_log_records_actions(client, admin, nurse, patient):
    actions = [a["action"] for a in client.get("/api/auth/audit", headers=admin).json()]
    for expected in ("SETUP_ADMIN", "USER_CREATED", "LOGIN", "PATIENT_ADMITTED"):
        assert expected in actions


def test_passwords_are_hashed(client, admin):
    import database
    with database.get_connection() as conn:
        stored = conn.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()[0]
    assert "adminpass1" not in stored and stored.startswith("pbkdf2_sha256$")
