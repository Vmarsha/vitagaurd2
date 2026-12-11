/**
 * Site-wide settings. Override in frontend/.env, e.g.
 *   VITE_FACILITY_NAME="SJBIT Research Ward"
 */
const env = ((import.meta as Record<string, any>).env || {}) as Record<string, string | undefined>;

export const FACILITY_NAME = env.VITE_FACILITY_NAME || 'SJBIT Research Ward';
export const FACILITY_UNIT = env.VITE_FACILITY_UNIT || 'Step-Down';

/** How often the ESP32 firmware posts a reading (SEND_INTERVAL_MS). */
export const ESP32_UPDATE_SECONDS = 2;

export const RESEARCH_DISCLAIMER =
  'Research prototype — not a certified medical device. Do not use for clinical decisions.';

const apiBase = env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1';
/** Backend root without /api/v1 (e.g. http://192.168.29.99:8000). */
export const BACKEND_ROOT = apiBase.replace(/\/api\/v1\/?$/, '').replace(/\/+$/, '');
