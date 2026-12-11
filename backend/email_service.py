"""
Email alert service for VitaGuard.

Enhancements:
- One-tap acknowledge link in every alert email (doctor taps on phone → alert marked acknowledged)
- Telegram alert support alongside email
- HTML email with clear vitals table
"""
import html
import os
import smtplib
import secrets
import threading
from pathlib import Path
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

_ack_lock = threading.Lock()


def is_configured() -> bool:
    keys = ("SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "ALERT_FROM_EMAIL")
    values = [os.getenv(k) or "" for k in keys]
    return all(values) and not any("your-" in v for v in values)


def _telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN")) and bool(os.getenv("TELEGRAM_CHAT_ID"))


def send_telegram_alert(message: str) -> dict:
    """Send a Telegram message. Returns {sent, reason}."""
    if not _telegram_configured():
        return {"sent": False, "reason": "Telegram not configured"}
    try:
        import urllib.request
        import urllib.parse
        import json as _json

        token = os.getenv("TELEGRAM_BOT_TOKEN")
        chat_id = os.getenv("TELEGRAM_CHAT_ID")
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data = urllib.parse.urlencode({
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "Markdown",
        }).encode()
        req = urllib.request.Request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            result = _json.loads(resp.read())
        if result.get("ok"):
            return {"sent": True, "reason": "Telegram sent"}
        return {"sent": False, "reason": str(result)}
    except Exception as exc:
        return {"sent": False, "reason": f"Telegram error: {exc}"}


def generate_ack_token() -> str:
    """Generate a secure one-time token for one-tap acknowledge."""
    return secrets.token_urlsafe(32)


def _make_ack_url(reading_id: int, token: str) -> str:
    base = (
        os.getenv("API_BASE_URL")
        or os.getenv("BACKEND_BASE_URL")
        or os.getenv("DASHBOARD_BASE_URL")
        or "http://localhost:8000"
    )
    return f"{base.rstrip('/')}/api/alerts/acknowledge/{reading_id}?token={token}"


def send_alert_email(
    to_email: str,
    subject: str,
    body: str,
    reading_id: int | None = None,
    ack_token: str | None = None,
    vitals_html: str = "",
) -> dict:
    """Send an alert email with an optional one-tap acknowledge link.
    Returns a structured result instead of raising SMTP errors."""
    if not to_email:
        return {"sent": False, "reason": "Doctor email is missing"}
    if not is_configured():
        return {"sent": False, "reason": "SMTP is not configured; alert was recorded but not sent"}

    try:
        host = os.environ["SMTP_HOST"]
        port = int(os.environ["SMTP_PORT"])
        username = os.environ["SMTP_USERNAME"]
        password = (os.environ.get("SMTP_PASSWORD") or "").replace(" ", "").replace("-", "").strip()
        sender = os.environ["ALERT_FROM_EMAIL"]
        target = os.getenv("ALERT_OVERRIDE_EMAIL") or to_email

        ack_section = ""
        ack_html = ""
        if reading_id and ack_token:
            ack_url = _make_ack_url(reading_id, ack_token)
            ack_section = (
                f"\n\n--- ONE-TAP ACKNOWLEDGE ---\n"
                f"Tap this link from your phone to mark this alert as acknowledged:\n"
                f"{ack_url}\n"
                f"(Link expires after use. A fall stored offline still triggers a new alert.)\n"
            )
            escaped_url = html.escape(ack_url, quote=True)
            ack_html = f"""
        <div style="margin-top:24px;padding:16px;background:#f0fdf4;border-radius:8px;text-align:center;">
          <p style="margin:0 0 12px;font-weight:bold;color:#166534;">&#9889; One-Tap Acknowledge</p>
          <a href="{escaped_url}" style="background:#16a34a;color:#fff;padding:12px 32px;border-radius:6px;
             text-decoration:none;font-size:16px;font-weight:bold;">&#10003; Acknowledge Alert</a>
          <p style="margin:10px 0 0;font-size:11px;color:#6b7280;">Tap on your phone &mdash; marks alert acknowledged on dashboard</p>
        </div>"""

        plain_body = body + ack_section
        escaped_body = html.escape(body)
        html_body = f"""
    <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;">
      <div style="background:#dc2626;color:#fff;padding:16px;border-radius:8px 8px 0 0;">
        <h2 style="margin:0;">&#128680; VitaGuard Clinical Alert</h2>
      </div>
      <div style="border:1px solid #e5e7eb;border-top:0;padding:20px;border-radius:0 0 8px 8px;">
        <pre style="background:#f9fafb;padding:12px;border-radius:6px;font-size:13px;">{escaped_body}</pre>
        {vitals_html}
        {ack_html}
        <p style="margin-top:20px;font-size:11px;color:#9ca3af;">
          VitaGuard &mdash; SJB Institute of Technology, Bengaluru<br>
          Research prototype &mdash; verify the patient and measurements directly.
        </p>
      </div>
    </body></html>"""

        msg = MIMEMultipart("alternative")
        msg["From"] = sender
        msg["To"] = target
        msg["Subject"] = subject
        msg.attach(MIMEText(plain_body, "plain"))
        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(host, port, timeout=15) as smtp:
            smtp.starttls()
            smtp.login(username, password)
            smtp.send_message(msg)
        return {"sent": True, "reason": "Email sent successfully"}
    except Exception as exc:
        return {"sent": False, "reason": f"SMTP error: {exc}"}
