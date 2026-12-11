/**
 * The backend stores times in UTC ("2026-10-27 19:34:12"). These helpers show
 * them in the local time zone (VITE_TIMEZONE, default Asia/Kolkata = IST).
 */
const env = ((import.meta as Record<string, any>).env || {}) as Record<string, string | undefined>;
export const TIMEZONE = env.VITE_TIMEZONE || 'Asia/Kolkata';

/** Parse a backend UTC timestamp. Strings that already carry a zone are left as-is. */
export function parseUtc(ts: string): Date | null {
  if (!ts) return null;
  const s = ts.trim().replace(' ', 'T');
  const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(s);
  const d = new Date(hasZone ? s : `${s}Z`);
  return isNaN(d.getTime()) ? null : d;
}

/** "2026-10-27 19:34:12" (UTC) -> "2026-10-28 01:04:12 IST" */
export function formatLocal(ts: string | null | undefined, withZone = true): string {
  if (!ts) return '—';
  // Already converted by the backend (ends with a zone name like IST)
  if (/[A-Z]{2,4}$/.test(ts.trim()) && !/UTC$/.test(ts.trim())) return ts;
  const d = parseUtc(ts.replace(/ UTC$/, ''));
  if (!d) return ts;
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-GB', {
      timeZone: TIMEZONE, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZoneName: 'short',
    }).formatToParts(d).map((p) => [p.type, p.value]),
  );
  const zone = TIMEZONE === 'Asia/Kolkata' ? 'IST' : parts.timeZoneName;
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}${withZone ? ` ${zone}` : ''}`;
}
