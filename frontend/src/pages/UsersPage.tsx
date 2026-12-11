import React, { useEffect, useState } from 'react';
import { Users, ScrollText, UserPlus, KeyRound } from 'lucide-react';
import { BACKEND_ROOT } from '../config';
import { AuthUser, Role, roleLabel, getUser, refreshMe } from '../services/auth';
import { formatLocal } from '../services/time';

interface AuditRow {
  id: number; created_at: string; username: string | null; full_name: string | null;
  role: string | null; action: string; target: string | null; details: string | null;
}

const ROLE_HELP: Record<Role, string> = {
  nurse: 'View, admit patients, enter vitals, acknowledge alerts',
  doctor: 'Nurse permissions + hospital transfer requests',
  admin: 'Everything + manage users and view the audit log',
};

async function api(path: string, method = 'GET', body?: unknown) {
  const res = await fetch(`${BACKEND_ROOT}/api/auth${path}`, {
    method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = Array.isArray(data?.detail) ? data.detail.map((x: any) => x.msg).join('; ') : data?.detail;
    throw new Error(d || `HTTP ${res.status}`);
  }
  return data;
}

export const UsersPage: React.FC = () => {
  const me = getUser();
  const [tab, setTab] = useState<'users' | 'audit'>('users');
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [audit, setAudit] = useState<AuditRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [form, setForm] = useState({ username: '', full_name: '', password: '', role: 'nurse' as Role });
  const [resetFor, setResetFor] = useState<number | null>(null);
  const [newPassword, setNewPassword] = useState('');

  const load = async () => {
    try {
      setError(null);
      if (tab === 'users') setUsers(await api('/users'));
      else setAudit(await api('/audit?limit=300'));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  useEffect(() => { load(); }, [tab]);

  const flash = (msg: string) => { setNotice(msg); setTimeout(() => setNotice(null), 4000); };

  const createUser = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const u = await api('/users', 'POST', form);
      setForm({ username: '', full_name: '', password: '', role: 'nurse' });
      flash(`Account created for ${u.full_name}.`);
      load();
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  };

  const update = async (u: AuthUser, changes: Record<string, unknown>, msg: string) => {
    try {
      await api(`/users/${u.id}`, 'PATCH', changes);
      flash(msg);
      if (u.id === me?.id) refreshMe();
      load();
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  };

  const input = 'px-3 py-2 bg-stone-50 border border-stone-300 rounded-lg text-xs text-[#2D312B] focus:outline-none focus:border-[#6B705C]';

  return (
    <div className="space-y-6 pb-12">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-serif text-[#2D312B]">Users &amp; Audit Log</h2>
          <p className="text-xs text-stone-500">Staff accounts for the dashboard, and a record of who did what.</p>
        </div>
        <div className="flex gap-2">
          {(['users', 'audit'] as const).map((t) => (
            <button key={t} onClick={() => setTab(t)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-bold border flex items-center gap-1.5 ${tab === t ? 'bg-[#2D312B] text-white border-[#2D312B]' : 'bg-white text-stone-600 border-stone-300'}`}>
              {t === 'users' ? <Users className="w-3.5 h-3.5" /> : <ScrollText className="w-3.5 h-3.5" />}
              {t === 'users' ? 'Users' : 'Audit log'}
            </button>
          ))}
        </div>
      </div>

      {error && <div role="alert" className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">{error}</div>}
      {notice && <div className="text-xs text-emerald-800 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2">{notice}</div>}

      {tab === 'users' && (
        <>
          <form onSubmit={createUser} className="p-5 rounded-2xl bg-white border border-stone-200 shadow-xs space-y-3">
            <h3 className="text-xs font-bold uppercase tracking-wider text-stone-700 flex items-center gap-1.5">
              <UserPlus className="w-4 h-4 text-[#6B705C]" /> Add a staff account
            </h3>
            <div className="grid grid-cols-1 md:grid-cols-5 gap-2">
              <input className={input} placeholder="Full name" required minLength={2} value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })} aria-label="Full name" />
              <input className={input} placeholder="Username" required minLength={3} pattern="[A-Za-z0-9_.\-]+" value={form.username}
                onChange={(e) => setForm({ ...form, username: e.target.value })} aria-label="Username" />
              <input className={input} type="password" placeholder="Password (min 8)" required minLength={8} value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })} aria-label="Password" autoComplete="new-password" />
              <select className={input} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })} aria-label="Role">
                <option value="nurse">Nurse</option>
                <option value="doctor">Doctor</option>
                <option value="admin">Admin</option>
              </select>
              <button type="submit" className="px-3 py-2 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold">Create account</button>
            </div>
            <p className="text-[11px] text-stone-500">{roleLabel[form.role]}: {ROLE_HELP[form.role]}.</p>
          </form>

          <div className="rounded-2xl bg-white border border-stone-200 shadow-xs overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-stone-50 text-stone-500 uppercase text-[10px] font-mono-data border-b border-stone-200">
                <tr>
                  <th className="py-2.5 px-4">Name</th><th className="py-2.5 px-4">Username</th><th className="py-2.5 px-4">Role</th>
                  <th className="py-2.5 px-4">Status</th><th className="py-2.5 px-4">Last login</th><th className="py-2.5 px-4">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {users.map((u) => (
                  <tr key={u.id} className={u.active ? '' : 'opacity-60'}>
                    <td className="py-2.5 px-4 font-semibold text-[#2D312B]">{u.full_name}{u.id === me?.id && <span className="ml-1.5 text-[10px] text-stone-400">(you)</span>}</td>
                    <td className="py-2.5 px-4 font-mono-data">{u.username}</td>
                    <td className="py-2.5 px-4">
                      <select className={input} value={u.role} aria-label={`Role for ${u.username}`}
                        onChange={(e) => update(u, { role: e.target.value }, `${u.full_name} is now ${e.target.value}.`)}>
                        <option value="nurse">Nurse</option><option value="doctor">Doctor</option><option value="admin">Admin</option>
                      </select>
                    </td>
                    <td className="py-2.5 px-4">{u.active ? <span className="text-emerald-700 font-semibold">Active</span> : <span className="text-stone-500">Disabled</span>}</td>
                    <td className="py-2.5 px-4 font-mono-data text-stone-500">{u.last_login_at ? formatLocal(u.last_login_at) : 'never'}</td>
                    <td className="py-2.5 px-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <button className="px-2.5 py-1 rounded border border-stone-300 hover:bg-stone-100"
                          onClick={() => update(u, { active: !u.active }, `${u.full_name} ${u.active ? 'disabled' : 'enabled'}.`)}>
                          {u.active ? 'Disable' : 'Enable'}
                        </button>
                        {resetFor === u.id ? (
                          <form className="flex items-center gap-1" onSubmit={(e) => {
                            e.preventDefault();
                            update(u, { password: newPassword }, `Password reset for ${u.full_name}.`);
                            setResetFor(null); setNewPassword('');
                          }}>
                            <input type="password" className={input} placeholder="New password" minLength={8} required autoFocus
                              value={newPassword} onChange={(e) => setNewPassword(e.target.value)} aria-label="New password" autoComplete="new-password" />
                            <button type="submit" className="px-2.5 py-1 rounded bg-[#2D312B] text-white">Save</button>
                            <button type="button" className="px-2 py-1 text-stone-500" onClick={() => setResetFor(null)}>Cancel</button>
                          </form>
                        ) : (
                          <button className="px-2.5 py-1 rounded border border-stone-300 hover:bg-stone-100 inline-flex items-center gap-1"
                            onClick={() => { setResetFor(u.id); setNewPassword(''); }}>
                            <KeyRound className="w-3 h-3" /> Reset password
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === 'audit' && (
        <div className="rounded-2xl bg-white border border-stone-200 shadow-xs overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-stone-50 text-stone-500 uppercase text-[10px] font-mono-data border-b border-stone-200">
              <tr><th className="py-2.5 px-4">Time</th><th className="py-2.5 px-4">User</th><th className="py-2.5 px-4">Action</th><th className="py-2.5 px-4">Target</th><th className="py-2.5 px-4">Details</th></tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {audit.length === 0 && <tr><td colSpan={5} className="py-6 text-center text-stone-400">No entries yet.</td></tr>}
              {audit.map((a) => (
                <tr key={a.id}>
                  <td className="py-2 px-4 font-mono-data text-stone-500 whitespace-nowrap">{formatLocal(a.created_at)}</td>
                  <td className="py-2 px-4">{a.full_name || a.username || '—'}{a.role && <span className="text-stone-400"> · {a.role}</span>}</td>
                  <td className={`py-2 px-4 font-mono-data font-semibold ${a.action.includes('FAILED') ? 'text-red-700' : 'text-[#2D312B]'}`}>{a.action.replace(/_/g, ' ').toLowerCase()}</td>
                  <td className="py-2 px-4">{a.target || '—'}</td>
                  <td className="py-2 px-4 text-stone-500 max-w-md">{a.details || ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
};
