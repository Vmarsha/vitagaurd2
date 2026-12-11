"""
VitaGuard backend — single FastAPI app serving:
  - Patient records + prediction API
  - Doctor escalation data
  - Hardware ingestion (ESP32 -> /api/hardware/ingest)
  - Dashboard summary metrics

Run with:
    uvicorn main:app --reload --host 0.0.0.0 --port 8000

The React frontend (frontend/) talks to this over CORS during development.
"""
try:
    from fastapi import Depends, FastAPI
except ModuleNotFoundError:
    import sys
    sys.exit(
        "\nThis Python doesn't have the VitaGuard packages installed:\n  " + sys.executable +
        "\n\nStart VitaGuard from Terminal instead:\n"
        "  cd ~/Desktop/vitagaurd-main\n"
        "  bash start.sh\n"
    )
from contextlib import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
import os
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent / ".env")

from database import init_db
from routers import patients, prediction, doctors, hardware, dashboard, websocket, api_v1, dashboard_state, alerts
import auth


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    from db_cleanup import start_cleanup_scheduler
    start_cleanup_scheduler()
    yield


app = FastAPI(title="VitaGuard API", version="2.0.0", lifespan=lifespan)

# CORS: only the dashboard may call the API from a browser.
# By default any localhost / 127.0.0.1 / 192.168.x.x origin is allowed (your
# Mac + LAN). Set ALLOWED_ORIGINS in backend/.env (comma-separated) to lock it
# down further, e.g. ALLOWED_ORIGINS=http://localhost:3001,http://192.168.29.99:3001
_origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_origin_regex=None if _origins else r"https?://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d+)?",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    """Real system status for the dashboard sidebar."""
    import email_service, ml_service
    from database import get_connection
    try:
        ml_service.get_model()
        model_ok = True
    except Exception:
        model_ok = False
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1").fetchone()
            last_hw = conn.execute(
                "SELECT MAX(created_at) t FROM readings WHERE source='hardware'").fetchone()["t"]
        db_ok = True
    except Exception:
        db_ok, last_hw = False, None
    return {
        "status": "VitaGuard backend running",
        "database": db_ok,
        "ml_model_loaded": model_ok,
        "email_alerts_configured": email_service.is_configured(),
        "device_key_required": bool(os.getenv("DEVICE_API_KEY")),
        "auth_enabled": auth.auth_enabled(),
        "last_hardware_reading_utc": last_hw,
    }


# Public: /api/health, /api/auth/status|setup|login.
# ESP32: /api/hardware/ingest uses X-Device-Key, not a user login.
# Everything else needs a logged-in dashboard user (see auth.py for roles).
STAFF = [Depends(auth.ANY_STAFF)]
app.include_router(auth.router)
app.include_router(hardware.router)          # GET endpoints protected inside
app.include_router(alerts.router)            # one-tap acknowledge (no auth — doctor phone link)
app.include_router(websocket.router)         # token checked inside
app.include_router(patients.router, dependencies=STAFF)
app.include_router(prediction.router, dependencies=STAFF)
app.include_router(doctors.router, dependencies=STAFF)
app.include_router(dashboard.router, dependencies=STAFF)
app.include_router(api_v1.router, dependencies=STAFF)
app.include_router(dashboard_state.router, dependencies=STAFF)


if __name__ == "__main__":
    # Lets you start the backend with `python main.py` (or the Run button in
    # VS Code) instead of typing the uvicorn command.
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True,
                app_dir=str(Path(__file__).parent))
