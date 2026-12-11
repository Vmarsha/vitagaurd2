"""
Times are stored in UTC (SQLite datetime('now')). They are converted to the
local time zone only for display. Set TIMEZONE in backend/.env
(default Asia/Kolkata -> IST).
"""
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    LOCAL_TZ = ZoneInfo(os.getenv("TIMEZONE", "Asia/Kolkata"))
except ZoneInfoNotFoundError:
    LOCAL_TZ = ZoneInfo("Asia/Kolkata")


def to_local(ts, fmt: str = "%Y-%m-%d %H:%M:%S %Z") -> str:
    """'2026-10-27 19:34:12' (UTC) -> '2026-10-28 01:04:12 IST'. Returns '' for empty input."""
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", ""))
    except ValueError:
        return str(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ).strftime(fmt)
