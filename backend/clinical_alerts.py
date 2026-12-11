"""
Deterioration scoring + alert dispatch.

Improvements over v1:
  - One-tap acknowledge link embedded in every alert email.
  - Automatic escalation: if nobody acknowledges within ESCALATION_MINUTES (5 min),
    the alert is re-sent to the ICU team (level 1), then ward in-charge (level 2).
  - Telegram alerts sent instantly alongside email.
  - Temperatures are stored in °F, so thresholds here are in °F.
  - Missing vitals (NULL, or <= 0 from old firmware) are ignored, never scored
    as abnormal. A dead SpO2 sensor must not look like a desaturating patient.
  - Alert cooldown: the ESP32 posts every 2 s, so without a cooldown one bad
    stretch would send ~30 emails a minute. A new email is only sent when
      * there was no alert for this patient within ALERT_COOLDOWN_SECONDS, or
      * the risk level got worse than the last alert, or
      * a fall was detected (every fall is a new event).
    Skipped readings are marked alert_status='SUPPRESSED_DUPLICATE'.
"""
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

from database import get_connection
from email_service import send_alert_email, send_telegram_alert, generate_ack_token
from timeutil import to_local

ALERT_LEVELS = {"HIGH", "CRITICAL", "EMERGENCY"}
RISK_RANK = {"LOW": 0, "MONITOR": 1, "HIGH": 2, "CRITICAL": 3, "EMERGENCY": 4}
ALERT_COOLDOWN_SECONDS = int(os.getenv("ALERT_COOLDOWN_SECONDS", "300"))
ESCALATION_MINUTES     = int(os.getenv("ESCALATION_MINUTES", "5"))

TEMP_ABNORMAL_F = 100.4   # 38 °C
TEMP_DELTA_F    = 0.9     # 0.5 °C

# Deterioration compares the current reading with a baseline from a few
# minutes earlier (readings 2 s apart barely change).
BASELINE_MINUTES = (2, 15)

# Escalation contacts — set in backend/.env to enable the ladder
ESCALATION_EMAILS = [
    os.getenv("ESCALATION_EMAIL_1", ""),   # ICU team  (level 1, after ESCALATION_MINUTES)
    os.getenv("ESCALATION_EMAIL_2", ""),   # Ward in-charge (level 2, after 2×ESCALATION_MINUTES)
]


def _valid(value, low=0.0):
    """Return a float, or None if the value is missing / a sentinel."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > low else None


def _median(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _abnormal_params(hr, spo2, temp):
    reasons = []
    if hr is not None and (hr > 120 or hr < 50):
        reasons.append(f"Heart rate {hr:.0f} BPM out of range")
    if spo2 is not None and spo2 < 94:
        reasons.append(f"SpO₂ {spo2:.0f}% below 94%")
    if temp is not None and temp >= TEMP_ABNORMAL_F:
        reasons.append(f"Temperature {temp:.1f}°F (fever)")
    return reasons


def calculate_deterioration(patient_id: str, current: dict,
                            exclude_reading_id: int | None = None) -> dict:
    if not patient_id:
        return {"score": 0, "trend": "INSUFFICIENT_HISTORY", "reasons": [], "missing_vitals": []}

    hr   = _valid(current.get("heart_rate"))
    spo2 = _valid(current.get("spo2"))
    temp = _valid(current.get("temperature"))

    missing = [n for n, v in (("heart rate", hr), ("SpO₂", spo2), ("temperature", temp)) if v is None]

    skip_id = exclude_reading_id or current.get("id") or -1
    lo, hi = BASELINE_MINUTES
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT heart_rate, spo2, temperature FROM readings "
            "WHERE patient_id=? AND id != ? "
            "AND created_at BETWEEN datetime('now', ?) AND datetime('now', ?) "
            "ORDER BY id DESC LIMIT 200",
            (patient_id, skip_id, f"-{hi} minutes", f"-{lo} minutes"),
        ).fetchall()
        if not rows:
            rows = conn.execute(
                "SELECT heart_rate, spo2, temperature FROM readings "
                "WHERE patient_id=? AND id != ? ORDER BY id DESC LIMIT 5",
                (patient_id, skip_id),
            ).fetchall()

    score, reasons = 0.0, []

    if rows:
        base_hr   = _median(_valid(r["heart_rate"]) for r in rows)
        base_spo2 = _median(_valid(r["spo2"]) for r in rows)
        base_temp = _median(_valid(r["temperature"]) for r in rows)

        if hr is not None and base_hr is not None and hr - base_hr >= 10:
            d = hr - base_hr
            score += min(25, d)
            reasons.append(f"Heart rate rose by {d:.0f} BPM vs baseline")
        if spo2 is not None and base_spo2 is not None and spo2 - base_spo2 <= -2:
            d = base_spo2 - spo2
            score += min(30, d * 8)
            reasons.append(f"SpO₂ fell by {d:.1f}% vs baseline")
        if temp is not None and base_temp is not None and temp - base_temp >= TEMP_DELTA_F:
            d = temp - base_temp
            score += min(20, d * 8)
            reasons.append(f"Temperature rose by {d:.1f}°F vs baseline")

    abnormal = _abnormal_params(hr, spo2, temp)
    score += len(abnormal) * 8
    reasons.extend(abnormal)

    if current.get("fall_detected"):
        score += 30
        reasons.append("Fall detected by MPU6050")

    if not rows:
        trend = "DETERIORATING" if score >= 30 else "MONITORING_REQUIRED" if score >= 10 else "BASELINE"
    elif score >= 60:
        trend = "RAPID_DETERIORATION"
    elif score >= 30:
        trend = "DETERIORATING"
    elif score >= 10:
        trend = "MONITORING_REQUIRED"
    else:
        trend = "STABLE"

    return {
        "score": min(100, round(score)),
        "trend": trend,
        "reasons": reasons,
        "missing_vitals": missing,
    }


def _cooldown_check(row: dict) -> str | None:
    """Return a reason string if this alert should be suppressed, else None."""
    if row.get("fall_detected"):
        return None  # every fall is a new event
    with get_connection() as conn:
        last = conn.execute(
            "SELECT risk_level, alert_sent_at FROM readings "
            "WHERE patient_id=? AND id != ? AND alert_status IN ('SENT','PENDING','ACKNOWLEDGED') "
            "AND alert_sent_at IS NOT NULL ORDER BY id DESC LIMIT 1",
            (row.get("patient_id"), row["id"]),
        ).fetchone()
    if not last or not last["alert_sent_at"]:
        return None
    try:
        sent_dt = datetime.fromisoformat(str(last["alert_sent_at"]).replace("Z", "+00:00"))
        if sent_dt.tzinfo is None:
            now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        else:
            now_dt = datetime.now(timezone.utc)
        elapsed = (now_dt - sent_dt).total_seconds()
    except (ValueError, TypeError):
        return None
    if elapsed >= ALERT_COOLDOWN_SECONDS:
        return None
    new_rank = RISK_RANK.get((row.get("risk_level") or "").upper(), 0)
    old_rank = RISK_RANK.get((last["risk_level"] or "").upper(), 0)
    if new_rank > old_rank:
        return None  # escalation — always alert
    return f"Duplicate within {ALERT_COOLDOWN_SECONDS}s cooldown (last alert {int(elapsed)}s ago)"


def _fmt(value, unit=""):
    return f"{value}{unit}" if _valid(value) is not None else "not measured"


def _schedule_escalation(reading_id: int, level: int, delay_seconds: int):
    """Schedule an automatic escalation if the alert is not acknowledged in time."""
    def _escalate():
        import time as _time
        _time.sleep(delay_seconds)
        with get_connection() as conn:
            row = conn.execute(
                "SELECT r.*, p.name AS patient_name FROM readings r "
                "LEFT JOIN patients p ON r.patient_id = p.patient_id "
                "WHERE r.id = ?", (reading_id,)
            ).fetchone()
        if not row:
            return
        row = dict(row)
        # Only escalate if still unacknowledged
        if row.get("acknowledged_at"):
            return
        # Pick escalation contact
        escalation_email = ESCALATION_EMAILS[level - 1] if level <= len(ESCALATION_EMAILS) else ""
        level_labels = {1: "ICU Team", 2: "Ward In-Charge"}
        label = level_labels.get(level, f"Level-{level}")
        risk = (row.get("risk_level") or "").upper()

        subject = (
            f"[VitaGuard] ESCALATION L{level} ({label}) — "
            f"{row.get('condition')} — {row.get('patient_name') or row.get('patient_id')}"
        )
        body = (
            f"⚠️  ESCALATION — Alert not acknowledged within {ESCALATION_MINUTES} min\n"
            f"Escalated to : {label}\n\n"
            f"Patient   : {row.get('patient_name')} ({row.get('patient_id')})\n"
            f"Condition : {row.get('condition')}\n"
            f"Risk Level: {risk}\n"
            f"Original Doctor: {row.get('doctor_name')}\n\n"
            f"Vitals\n------\n"
            f"Heart Rate  : {_fmt(row.get('heart_rate'), ' BPM')}\n"
            f"SpO2        : {_fmt(row.get('spo2'), ' %')}\n"
            f"Temperature : {_fmt(row.get('temperature'), ' °F')}\n"
            f"Fall Detect : {'YES' if row.get('fall_detected') else 'No'}\n"
            f"Timestamp   : {to_local(row.get('created_at'))}\n\n"
            f"VitaGuard — SJB Institute of Technology, Bengaluru\n"
        )
        if escalation_email:
            send_alert_email(escalation_email, subject, body)

        tg_msg = (
            f"🚨 *ESCALATION L{level} — {label}*\n"
            f"*{row.get('patient_name')}* ({row.get('patient_id')})\n"
            f"Risk: *{risk}*  |  {row.get('condition')}\n"
            f"Not acknowledged after {ESCALATION_MINUTES} min!"
        )
        send_telegram_alert(tg_msg)

        # Mark escalation level in DB
        with get_connection() as conn:
            conn.execute(
                "UPDATE readings SET escalation_level=? WHERE id=? AND acknowledged_at IS NULL",
                (level, reading_id)
            )
        # Schedule next level if another contact is configured
        next_level = level + 1
        if next_level <= len(ESCALATION_EMAILS) and ESCALATION_EMAILS[next_level - 1]:
            _schedule_escalation(reading_id, next_level, delay_seconds)

    t = threading.Thread(target=_escalate, daemon=True, name=f"escalation-{reading_id}-L{level}")
    t.start()


def process_alert(reading_id: int, force: bool = False) -> dict:
    """Send email + Telegram alert for high/critical readings or falls, with cooldown."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT r.*, p.name as patient_name FROM readings r "
            "LEFT JOIN patients p ON r.patient_id = p.patient_id "
            "WHERE r.id = ?", (reading_id,)
        ).fetchone()

    if not row:
        return {"status": "missing", "sent": False, "reason": "Reading not found"}

    row = dict(row)
    risk = (row.get("risk_level") or "").upper()
    news2_high = (row.get("news2_score") or 0) >= 7
    if not force and risk not in ALERT_LEVELS and not row.get("fall_detected") and not news2_high:
        return {"status": "skipped", "sent": False, "reason": f"Risk level {risk} not in alert levels"}

    if not force:
        suppressed = _cooldown_check(row)
        if suppressed:
            with get_connection() as conn:
                conn.execute(
                    "UPDATE readings SET alert_status='SUPPRESSED_DUPLICATE', alert_reason=? WHERE id=?",
                    (suppressed, reading_id))
            return {"status": "suppressed", "sent": False, "reason": suppressed}

    # Generate a secure one-time acknowledge token
    ack_token = generate_ack_token()
    with get_connection() as conn:
        conn.execute(
            "UPDATE readings SET escalation_token=?, escalation_level=0 WHERE id=?",
            (ack_token, reading_id)
        )

    headline = "FALL DETECTED" if row.get("fall_detected") else risk
    subject = (
        f"[VitaGuard] {headline} Alert — "
        f"{row.get('condition')} — {row.get('patient_name') or row.get('patient_id')}"
    )
    news2_line = (
        f"NEWS2       : {row.get('news2_score')} ({row.get('news2_risk')})"
        + ("" if row.get("news2_complete") else " — partial, some vitals not measured")
        if row.get("news2_score") is not None else "NEWS2       : not available"
    )
    body = (
        f"VitaGuard Clinical Alert\n"
        f"========================\n"
        f"Patient   : {row.get('patient_name')} ({row.get('patient_id')})\n"
        f"Condition : {row.get('condition')}\n"
        f"Risk Level: {risk}\n"
        f"Doctor    : {row.get('doctor_name')}\n\n"
        f"Vitals\n"
        f"------\n"
        f"Heart Rate  : {_fmt(row.get('heart_rate'), ' BPM')}\n"
        f"SpO2        : {_fmt(row.get('spo2'), ' %')}\n"
        f"Temperature : {_fmt(row.get('temperature'), ' °F')}\n"
        f"Fall Detect : {'YES' if row.get('fall_detected') else 'No'}\n"
        f"{news2_line}\n"
        f"Deterioration score: {row.get('deterioration_score') or 0}/100\n"
        + (f"Not measured (model used defaults): {row.get('imputed_features')}\n"
           if row.get("imputed_features") else "")
        + f"\nTimestamp   : {to_local(row.get('created_at'))}\n"
        f"Reading ID  : {reading_id}\n\n"
        f"VitaGuard — SJB Institute of Technology, Bengaluru\n"
        f"Research prototype — verify the patient and measurements directly.\n"
    )

    doctor_email = row.get("doctor_email") or ""
    result = send_alert_email(
        doctor_email, subject, body,
        reading_id=reading_id, ack_token=ack_token
    )

    # Telegram — instant phone notification alongside email
    tg_msg = (
        f"🚨 *VitaGuard Alert — {headline}*\n"
        f"*{row.get('patient_name')}* ({row.get('patient_id')})\n"
        f"Risk: *{risk}*  |  {row.get('condition')}\n"
        f"HR: {_fmt(row.get('heart_rate'), ' BPM')}  "
        f"SpO₂: {_fmt(row.get('spo2'), '%')}  "
        f"Temp: {_fmt(row.get('temperature'), '°F')}\n"
        f"Doctor: {row.get('doctor_name')}\n"
        f"NEWS2: {row.get('news2_score') if row.get('news2_score') is not None else 'N/A'}"
    )
    send_telegram_alert(tg_msg)

    new_status = "SENT" if result.get("sent") else "PENDING"
    reason = "Fall detected" if row.get("fall_detected") else result.get("reason", "")
    with get_connection() as conn:
        conn.execute(
            "UPDATE readings SET alert_status=?, alert_sent_at=?, alert_reason=? WHERE id=?",
            (new_status, datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), reason, reading_id)
        )

    # Automatic escalation ladder — only fires if ESCALATION_EMAIL_1 is configured
    if ESCALATION_EMAILS[0]:
        _schedule_escalation(reading_id, 1, ESCALATION_MINUTES * 60)

    return {"status": "success", "sent": result.get("sent", False), "reason": result.get("reason", "")}
