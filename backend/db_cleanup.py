"""
Database maintenance job for VitaGuard.

Runs automatically every hour (started from main.py on startup).

Problem: at one reading every 2 seconds the database grows by ~43,000 rows per
day. On a Raspberry Pi SD card or a laptop this fills storage within days and
slows every query.

Solution: readings older than DB_THINNING_HOURS (default 24 h) are thinned to
one per minute per patient.  Alerts, falls, and manual entries are always kept
in full — nothing clinically important is ever deleted.
"""
import os
import threading
import time
import logging

logger = logging.getLogger("vitaguard.db_cleanup")

THINNING_AFTER_HOURS = int(os.getenv("DB_THINNING_HOURS", "24"))
RUN_EVERY_SECONDS    = int(os.getenv("DB_CLEANUP_INTERVAL_S", "3600"))


def run_cleanup() -> int:
    """Delete redundant hardware readings older than THINNING_AFTER_HOURS.

    Keeps:
      - The first reading in each (patient_id, calendar-minute) bucket
      - All readings where fall_detected = 1
      - All readings with alert_status not in (NOT_REQUIRED, SUPPRESSED_DUPLICATE)
      - All manual entries (source != 'hardware')

    Returns the number of rows deleted.
    """
    from database import get_connection  # local import avoids circular import at module level
    try:
        threshold = f"-{THINNING_AFTER_HOURS} hours"
        with get_connection() as conn:
            deleted = conn.execute("""
                DELETE FROM readings
                WHERE source = 'hardware'
                  AND fall_detected = 0
                  AND (alert_status IS NULL
                       OR alert_status IN ('NOT_REQUIRED', 'SUPPRESSED_DUPLICATE'))
                  AND created_at < datetime('now', ?)
                  AND id NOT IN (
                      SELECT MIN(id)
                      FROM readings
                      WHERE source = 'hardware'
                        AND created_at < datetime('now', ?)
                      GROUP BY patient_id,
                               strftime('%Y-%m-%dT%H:%M', created_at)
                  )
            """, (threshold, threshold)).rowcount
            if deleted:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if deleted:
            logger.info(
                "DB cleanup: removed %d redundant hardware readings (older than %d h)",
                deleted, THINNING_AFTER_HOURS
            )
        return deleted
    except Exception as exc:
        logger.error("DB cleanup error: %s", exc)
        return 0


def start_cleanup_scheduler():
    """Start a daemon thread that runs the cleanup job every RUN_EVERY_SECONDS.

    Waits 5 minutes after startup before the first run so the server starts fast.
    """
    def _loop():
        time.sleep(300)   # 5-minute grace period on startup
        while True:
            run_cleanup()
            time.sleep(RUN_EVERY_SECONDS)

    t = threading.Thread(target=_loop, daemon=True, name="db-cleanup")
    t.start()
    logger.info(
        "DB cleanup scheduler started (runs every %d s, thins readings older than %d h)",
        RUN_EVERY_SECONDS, THINNING_AFTER_HOURS
    )
