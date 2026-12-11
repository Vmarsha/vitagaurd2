/**
 * Dashboard login state.
 *
 * - The login token is kept in localStorage so a page refresh stays logged in.
 * - installAuthFetch() wraps window.fetch once, so EVERY request to the
 *   VitaGuard backend carries "Authorization: Bearer <token>" — no page needs
 *   to remember to add it.
 * - A 401 from the backend (expired / revoked session) logs the user out.
 */
import { useEffect, useState } from 'react';
import { BACKEND_ROOT } from '../config';

export type Role = 'admin' | 'doctor' | 'nurse';

export interface AuthUser {
  id: number;
  username: string;
  full_name: string;
  role: Role;
  active: boolean;
  created_at?: string | null;
  last_login_at?: string | null;
}

const TOKEN_KEY = 'vg_token';
const USER_KEY = 'vg_user';

const read = (k: string): string | null => {
  try { return localStorage.getItem(k); } catch { return null; }
};
const write = (k: string, v: string | null) => {
  try { if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* ignore */ }
};

let token: string | null = read(TOKEN_KEY);
let user: AuthUser | null = (() => {
  try { return JSON.parse(read(USER_KEY) || 'null'); } catch { return null; }
})();
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

export const getToken = () => token;
export const getUser = () => user;

function setSession(t: string | null, u: AuthUser | null) {
  token = t; user = u;
  write(TOKEN_KEY, t);
  write(USER_KEY, u ? JSON.stringify(u) : null);
  notify();
}

export function logout() {
  setSession(null, null);
}

const isBackendUrl = (url: string) =>
  url.startsWith(BACKEND_ROOT) || url.startsWith('/api/');

let installed = false;
export function installAuthFetch() {
  if (installed || typeof window === 'undefined') return;
  installed = true;
  const original = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    if (!isBackendUrl(url) || !token) return original(input, init);
    const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined));
    if (!headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);
    const res = await original(input, { ...init, headers });
    if (res.status === 401 && !url.includes('/api/auth/login')) logout();
    return res;
  };
}

async function postJson(path: string, body: unknown) {
  const res = await fetch(`${BACKEND_ROOT}${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data?.detail)
      ? data.detail.map((d: any) => d.msg).join('; ')
      : data?.detail;
    throw new Error(detail || `Request failed (HTTP ${res.status})`);
  }
  return data;
}

export async function getAuthStatus(): Promise<{ auth_enabled: boolean; setup_required: boolean }> {
  const res = await fetch(`${BACKEND_ROOT}/api/auth/status`);
  if (!res.ok) throw new Error('Backend not reachable');
  return res.json();
}

export async function login(username: string, password: string) {
  const d = await postJson('/api/auth/login', { username, password });
  setSession(d.token, d.user);
}

export async function setupAdmin(username: string, fullName: string, password: string) {
  const d = await postJson('/api/auth/setup', { username, full_name: fullName, password });
  setSession(d.token, d.user);
}

/** Re-check the stored session with the backend (e.g. after a role change). */
export async function refreshMe() {
  if (!token) return;
  const res = await fetch(`${BACKEND_ROOT}/api/auth/me`);
  if (res.ok) setSession(token, await res.json());
}

/** React hook: re-renders when the user logs in or out. */
export function useAuth() {
  const [, force] = useState(0);
  useEffect(() => {
    const l = () => force((n) => n + 1);
    listeners.add(l);
    return () => { listeners.delete(l); };
  }, []);
  return { user, token, logout };
}

export const roleLabel: Record<Role, string> = { admin: 'Admin', doctor: 'Doctor', nurse: 'Nurse' };
