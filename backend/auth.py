"""
Dashboard login, roles and audit log.

Roles
  nurse   view everything, admit patients, enter vitals, acknowledge alerts
  doctor  everything a nurse can do + hospital transfer requests, resend alerts
  admin   everything + manage user accounts, delete patients, view the audit log

How it works
  - Passwords are stored as PBKDF2-SHA256 hashes (never in plain text).
  - Logging in returns a signed token (JWT, valid TOKEN_HOURS hours). The
    dashboard sends it as  Authorization: Bearer <token>  on every request.
  - The first time the dashboard opens with no users, it asks you to create
    the admin account (POST /api/auth/setup works only while no users exist).
  - The ESP32 does NOT use these logins; it uses X-Device-Key (DEVICE_API_KEY).

Settings (backend/.env)
  AUTH_ENABLED=true     set to false to turn logins off (development only)
  JWT_SECRET=...        signing key; generated into backend/.secret_key if unset
  TOKEN_HOURS=12
"""
import hashlib
import hmac
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from database import get_connection

ROLES = ("admin", "doctor", "nurse")
TOKEN_HOURS = float(os.getenv("TOKEN_HOURS", "12"))
PBKDF2_ITERATIONS = 200_000
_SECRET_FILE = Path(os.getenv("SECRET_KEY_FILE", Path(__file__).parent / ".secret_key"))


def auth_enabled() -> bool:
    return os.getenv("AUTH_ENABLED", "true").strip().lower() not in ("0", "false", "no", "off")


def _secret() -> str:
    env = os.getenv("JWT_SECRET")
    if env:
        return env
    if not _SECRET_FILE.exists():
        _SECRET_FILE.write_text(secrets.token_hex(32))
        try:
            _SECRET_FILE.chmod(0o600)
        except OSError:
            pass
    return _SECRET_FILE.read_text().strip()


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------------------
# Tokens and the current user
# ---------------------------------------------------------------------------
def create_token(user: dict) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user["id"]), "role": user["role"],
               "iat": now, "exp": now + timedelta(hours=TOKEN_HOURS)}
    return jwt.encode(payload, _secret(), algorithm="HS256")


def _public(user: dict) -> dict:
    return {"id": user["id"], "username": user["username"], "full_name": user["full_name"],
            "role": user["role"], "active": bool(user["active"]),
            "created_at": user.get("created_at"), "last_login_at": user.get("last_login_at")}


DEV_USER = {"id": 0, "username": "dev", "full_name": "Development user", "role": "admin",
            "active": 1, "created_at": None, "last_login_at": None}


def user_from_token(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    try:
        payload = jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=? AND active=1", (int(payload["sub"]),)).fetchone()
    return dict(row) if row else None


def current_user(request: Request) -> dict:
    """FastAPI dependency: the logged-in user, or 401."""
    if not auth_enabled():
        return DEV_USER
    header = request.headers.get("Authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else None
    user = user_from_token(token)
    if not user:
        raise HTTPException(401, "Not logged in or session expired",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


def require_role(*roles: str):
    """FastAPI dependency factory: allow only the given roles."""
    def checker(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, f"This action needs one of these roles: {', '.join(roles)}")
        return user
    return checker


ANY_STAFF = require_role("admin", "doctor", "nurse")
DOCTOR_OR_ADMIN = require_role("admin", "doctor")
ADMIN_ONLY = require_role("admin")


# ---------------------------------------------------------------------------
# Audit log
# ---------------------------------------------------------------------------
def audit(user: Optional[dict], action: str, target: str = "", details: str = "") -> None:
    u = user or {}
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO audit_log (username, full_name, role, action, target, details) VALUES (?,?,?,?,?,?)",
            (u.get("username"), u.get("full_name"), u.get("role"), action, target, details[:1000]))


def user_label(user: dict) -> str:
    return f"{user['full_name']} ({user['role']})"


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
router = APIRouter(prefix="/api/auth", tags=["auth"])

# simple brute-force protection: 5 failed logins per username -> 5 minute lock
_failed: dict = {}
MAX_FAILS, LOCK_SECONDS = 5, 300


class SetupIn(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    full_name: str = Field(min_length=2, max_length=80)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class UserCreate(SetupIn):
    role: str = Field(pattern="^(admin|doctor|nurse)$")


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    role: Optional[str] = Field(default=None, pattern="^(admin|doctor|nurse)$")
    active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)


def _user_count() -> int:
    with get_connection() as conn:
        return conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]


@router.get("/status")
def status():
    """Public: tells the dashboard whether to show login or first-time setup."""
    return {"auth_enabled": auth_enabled(), "setup_required": auth_enabled() and _user_count() == 0}


@router.post("/setup")
def setup(data: SetupIn):
    """Create the first admin account. Only works while there are no users."""
    if _user_count() > 0:
        raise HTTPException(409, "Setup already done — log in instead")
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, full_name, role, password_hash) VALUES (?,?,?,?)",
            (data.username.lower(), data.full_name.strip(), "admin", hash_password(data.password)))
        user = dict(conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone())
    audit(user, "SETUP_ADMIN", user["username"])
    return {"token": create_token(user), "user": _public(user)}


@router.post("/login")
def login(data: LoginIn):
    username = data.username.strip().lower()
    fails = _failed.get(username)
    if fails and fails[0] >= MAX_FAILS and time.time() - fails[1] < LOCK_SECONDS:
        raise HTTPException(429, "Too many failed attempts — try again in a few minutes")

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    user = dict(row) if row else None
    if not user or not user["active"] or not verify_password(data.password, user["password_hash"]):
        count = (fails[0] + 1) if fails and time.time() - fails[1] < LOCK_SECONDS else 1
        _failed[username] = (count, time.time())
        audit({"username": username}, "LOGIN_FAILED", username)
        raise HTTPException(401, "Wrong username or password")

    _failed.pop(username, None)
    with get_connection() as conn:
        conn.execute("UPDATE users SET last_login_at=datetime('now') WHERE id=?", (user["id"],))
    audit(user, "LOGIN", username)
    return {"token": create_token(user), "user": _public(user)}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return _public(user)


@router.get("/users")
def list_users(admin: dict = Depends(ADMIN_ONLY)):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY role, full_name").fetchall()
    return [_public(dict(r)) for r in rows]


@router.post("/users")
def create_user(data: UserCreate, admin: dict = Depends(ADMIN_ONLY)):
    try:
        with get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, full_name, role, password_hash) VALUES (?,?,?,?)",
                (data.username.lower(), data.full_name.strip(), data.role, hash_password(data.password)))
            user = dict(conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone())
    except Exception as e:
        if "UNIQUE" in str(e):
            raise HTTPException(409, "That username is already taken")
        raise
    audit(admin, "USER_CREATED", user["username"], f"role={user['role']}")
    return _public(user)


@router.patch("/users/{user_id}")
def update_user(user_id: int, data: UserUpdate, admin: dict = Depends(ADMIN_ONLY)):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, "User not found")
        target = dict(row)
        # never lock out the last active admin
        if target["role"] == "admin" and (data.active is False or (data.role and data.role != "admin")):
            admins = conn.execute("SELECT COUNT(*) c FROM users WHERE role='admin' AND active=1").fetchone()["c"]
            if admins <= 1:
                raise HTTPException(400, "Keep at least one active admin account")
        changes = []
        if data.full_name is not None:
            conn.execute("UPDATE users SET full_name=? WHERE id=?", (data.full_name.strip(), user_id)); changes.append("name")
        if data.role is not None:
            conn.execute("UPDATE users SET role=? WHERE id=?", (data.role, user_id)); changes.append(f"role={data.role}")
        if data.active is not None:
            conn.execute("UPDATE users SET active=? WHERE id=?", (int(data.active), user_id)); changes.append(f"active={data.active}")
        if data.password:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(data.password), user_id)); changes.append("password reset")
        updated = dict(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())
    audit(admin, "USER_UPDATED", target["username"], ", ".join(changes))
    return _public(updated)


@router.get("/audit")
def audit_log(limit: int = 200, admin: dict = Depends(ADMIN_ONLY)):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                            (min(max(limit, 1), 1000),)).fetchall()
    return [dict(r) for r in rows]
