"""
Alert acknowledge endpoint.
GET /api/alerts/acknowledge/{reading_id}?token=TOKEN
  - Verifies the token, marks the reading acknowledged, broadcasts a WebSocket update.
  - Returns a simple HTML page the doctor sees on their phone.
"""
from datetime import datetime, timezone
import hmac
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from database import get_connection

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


@router.get("/acknowledge/{reading_id}", response_class=HTMLResponse)
async def acknowledge_alert(reading_id: int, token: str = Query(...)):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT r.*, p.name AS patient_name FROM readings r "
            "LEFT JOIN patients p ON r.patient_id = p.patient_id "
            "WHERE r.id = ?", (reading_id,)
        ).fetchone()

    if not row:
        raise HTTPException(404, "Alert not found")

    row = dict(row)

    # Validate token
    if not row.get("escalation_token") or not hmac.compare_digest(row["escalation_token"], token):
        return HTMLResponse(_html_page(
            "Invalid Link",
            "This acknowledge link is invalid or has already been used.",
            "#dc2626"
        ), status_code=400)

    patient_name = row.get("patient_name") or row.get("patient_id") or "Unknown"

    # Already acknowledged?
    if row.get("acknowledged_at"):
        return HTMLResponse(_html_page(
            "Already Acknowledged",
            (f"This alert for {patient_name} was already "
             f"acknowledged at {row['acknowledged_at']}."),
            "#16a34a"
        ))

    # Mark acknowledged
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    with get_connection() as conn:
        conn.execute(
            "UPDATE readings SET acknowledged_at=?, alert_status='ACKNOWLEDGED', "
            "acknowledged_by='doctor-email-link', acknowledgement_note='Acknowledged via email link' "
            "WHERE id=?",
            (now, reading_id)
        )

    # Push WebSocket update so dashboard shows instantly
    try:
        from routers.websocket import broadcast_patient_telemetry
        await broadcast_patient_telemetry(row.get("patient_id"), {
            "type": "alert_acknowledged",
            "reading_id": reading_id,
            "patient_id": row.get("patient_id"),
            "acknowledged_at": now,
            "acknowledged_by": "doctor-email-link",
        })
    except Exception:
        pass

    return HTMLResponse(_html_page(
        "Alert Acknowledged",
        (f"Thank you. The alert for <strong>{patient_name}</strong> "
         f"(Risk: {row.get('risk_level', 'N/A')}) "
         f"has been marked as acknowledged on the VitaGuard dashboard."),
        "#16a34a"
    ))


def _html_page(title: str, message: str, color: str) -> str:
    is_ok = color == "#16a34a"
    icon = "&#10003;" if is_ok else "&#10007;"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>VitaGuard &mdash; {title}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
           display:flex; align-items:center; justify-content:center; min-height:100vh;
           margin:0; background:#f9fafb; }}
    .card {{ background:#fff; border-radius:16px; padding:32px; max-width:420px;
             text-align:center; box-shadow:0 4px 24px rgba(0,0,0,0.1); }}
    .icon {{ font-size:64px; margin-bottom:16px; color:{color}; }}
    h1 {{ color:{color}; font-size:24px; margin:0 0 12px; }}
    p {{ color:#374151; line-height:1.6; }}
    .brand {{ margin-top:24px; font-size:12px; color:#9ca3af; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">{icon}</div>
    <h1>{title}</h1>
    <p>{message}</p>
    <p class="brand">VitaGuard &middot; SJB Institute of Technology</p>
  </div>
</body>
</html>"""
