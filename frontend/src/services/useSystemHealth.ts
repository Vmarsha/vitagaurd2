import { useEffect, useState } from 'react';
import { BACKEND_ROOT } from '../config';

export interface SystemHealth {
  backendOnline: boolean;
  database: boolean;
  mlModelLoaded: boolean;
  emailAlertsConfigured: boolean;
  lastHardwareReadingUtc: string | null;
  checkedAt: number | null;
}

const OFFLINE: SystemHealth = {
  backendOnline: false, database: false, mlModelLoaded: false,
  emailAlertsConfigured: false, lastHardwareReadingUtc: null, checkedAt: null,
};

/** Polls GET /api/health so the dashboard shows the real system status. */
export function useSystemHealth(intervalMs = 15000): SystemHealth {
  const [health, setHealth] = useState<SystemHealth>(OFFLINE);

  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const res = await fetch(`${BACKEND_ROOT}/api/health`);
        if (!res.ok) throw new Error(String(res.status));
        const d = await res.json();
        if (active) setHealth({
          backendOnline: true,
          database: Boolean(d.database ?? true),
          mlModelLoaded: Boolean(d.ml_model_loaded ?? true),
          emailAlertsConfigured: Boolean(d.email_alerts_configured),
          lastHardwareReadingUtc: d.last_hardware_reading_utc ?? null,
          checkedAt: Date.now(),
        });
      } catch {
        if (active) setHealth({ ...OFFLINE, checkedAt: Date.now() });
      }
    };
    check();
    const t = setInterval(check, intervalMs);
    return () => { active = false; clearInterval(t); };
  }, [intervalMs]);

  return health;
}
