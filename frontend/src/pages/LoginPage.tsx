import React, { useEffect, useState } from 'react';
import { Activity, Lock, ShieldCheck, UserPlus, RefreshCw } from 'lucide-react';
import { getAuthStatus, login, setupAdmin } from '../services/auth';
import { FACILITY_NAME, RESEARCH_DISCLAIMER } from '../config';

type Mode = 'loading' | 'login' | 'setup' | 'offline';

/**
 * Shown when nobody is logged in. If the backend has no users yet it asks
 * for the first admin account instead.
 */
export const LoginPage: React.FC = () => {
  const [mode, setMode] = useState<Mode>('loading');
  const [username, setUsername] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const check = async () => {
    setMode('loading');
    try {
      const s = await getAuthStatus();
      setMode(s.setup_required ? 'setup' : 'login');
    } catch {
      setMode('offline');
    }
  };
  useEffect(() => { check(); }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (mode === 'setup' && password !== confirm) {
      setError('The two passwords do not match.');
      return;
    }
    setBusy(true);
    try {
      if (mode === 'setup') await setupAdmin(username.trim(), fullName.trim(), password);
      else await login(username.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed');
    } finally {
      setBusy(false);
    }
  };

  const input =
    'w-full px-3 py-2.5 bg-stone-50 border border-stone-300 rounded-lg text-sm text-[#2D312B] placeholder-stone-400 focus:outline-none focus:border-[#6B705C] focus:ring-2 focus:ring-[#6B705C]/20';

  return (
    <div className="min-h-screen w-screen bg-[#F8F9F5] flex items-center justify-center p-4">
      <div className="w-full max-w-md">
        <div className="flex items-center justify-center gap-3 mb-6">
          <div className="w-11 h-11 rounded-xl bg-[#2D312B] text-white flex items-center justify-center">
            <Activity className="w-6 h-6" />
          </div>
          <div>
            <div className="text-2xl font-serif italic text-[#2D312B] leading-tight">VitaGuard</div>
            <div className="text-xs text-stone-500">{FACILITY_NAME}</div>
          </div>
        </div>

        <div className="bg-white border border-stone-200 rounded-2xl shadow-sm p-6 space-y-5">
          {mode === 'loading' && <p className="text-sm text-stone-500 text-center py-6">Connecting to the backend…</p>}

          {mode === 'offline' && (
            <div className="text-center space-y-4 py-2">
              <p className="text-sm font-semibold text-[#2D312B]">Can’t reach the VitaGuard backend</p>
              <p className="text-xs text-stone-500">
                Start it with <code className="px-1 py-0.5 bg-stone-100 rounded">./start.sh</code> (or{' '}
                <code className="px-1 py-0.5 bg-stone-100 rounded">python main.py</code> in the backend folder), then try again.
              </p>
              <button onClick={check} className="px-4 py-2 rounded-lg bg-[#2D312B] text-white text-xs font-bold inline-flex items-center gap-2">
                <RefreshCw className="w-3.5 h-3.5" /> Try again
              </button>
            </div>
          )}

          {(mode === 'login' || mode === 'setup') && (
            <form onSubmit={submit} className="space-y-4">
              <div className="flex items-center gap-2">
                {mode === 'setup' ? <UserPlus className="w-5 h-5 text-[#6B705C]" /> : <Lock className="w-5 h-5 text-[#6B705C]" />}
                <h1 className="text-base font-bold text-[#2D312B]">
                  {mode === 'setup' ? 'Create the admin account' : 'Sign in'}
                </h1>
              </div>
              {mode === 'setup' && (
                <p className="text-xs text-stone-500">
                  First-time setup. This account can add doctors and nurses and see the audit log.
                </p>
              )}

              {mode === 'setup' && (
                <div className="space-y-1">
                  <label htmlFor="login-full-name" className="text-xs font-semibold text-stone-700">Full name</label>
                  <input id="login-full-name" className={input} value={fullName} onChange={(e) => setFullName(e.target.value)}
                    placeholder="e.g. Vimarsha Gowda" required minLength={2} autoComplete="name" />
                </div>
              )}
              <div className="space-y-1">
                <label htmlFor="login-username" className="text-xs font-semibold text-stone-700">Username</label>
                <input id="login-username" className={input} value={username} onChange={(e) => setUsername(e.target.value)}
                  required minLength={3} autoComplete="username" autoFocus pattern="[A-Za-z0-9_.\-]+" title="Letters, numbers, . _ -" />
              </div>
              <div className="space-y-1">
                <label htmlFor="login-password" className="text-xs font-semibold text-stone-700">Password</label>
                <input id="login-password" type="password" className={input} value={password} onChange={(e) => setPassword(e.target.value)}
                  required minLength={mode === 'setup' ? 8 : 1} autoComplete={mode === 'setup' ? 'new-password' : 'current-password'} />
                {mode === 'setup' && <p className="text-[11px] text-stone-400">At least 8 characters.</p>}
              </div>
              {mode === 'setup' && (
                <div className="space-y-1">
                  <label htmlFor="login-confirm" className="text-xs font-semibold text-stone-700">Confirm password</label>
                  <input id="login-confirm" type="password" className={input} value={confirm} onChange={(e) => setConfirm(e.target.value)}
                    required minLength={8} autoComplete="new-password" />
                </div>
              )}

              {error && (
                <div role="alert" className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">{error}</div>
              )}

              <button type="submit" disabled={busy} id="login-submit"
                className="w-full py-2.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 disabled:opacity-60 text-white text-sm font-bold">
                {busy ? 'Please wait…' : mode === 'setup' ? 'Create admin account' : 'Sign in'}
              </button>
              {mode === 'login' && (
                <p className="text-[11px] text-stone-400 text-center">Forgot your password? Ask an admin to reset it.</p>
              )}
            </form>
          )}
        </div>

        <p className="mt-4 text-[11px] text-stone-400 text-center flex items-center justify-center gap-1.5">
          <ShieldCheck className="w-3.5 h-3.5" /> {RESEARCH_DISCLAIMER}
        </p>
      </div>
    </div>
  );
};
