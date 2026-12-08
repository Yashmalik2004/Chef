import { FolderGit2, KeyRound, Search, ShieldCheck, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Button, Card, EmptyState, Field, Notice, PageHeader, Pill, errorMessage, fmtDate, fmtDateTime, fmtInt } from '../components/ui';
import { STATUS_META, timeAgo } from '../lib/format';
import { api } from '../lib/api';
import { pendingStep, useAuth } from '../lib/auth';
import type { ApiKeyView, MyUsage, ProjectCard } from '../lib/types';
import { PasswordChecklist, passwordChecks } from './Public';

const KEY_STATUS: Record<string, { label: string; color: string; text: string }> = {
  valid: { label: 'Valid', color: '#4ade9b', text: 'OpenAI accepted this key.' },
  unverified: { label: 'Not verified yet', color: '#ffb547', text: 'OpenAI couldn’t be reached to check this key. It will be used, and you can re-check it any time.' },
  invalid: { label: 'Rejected', color: '#ff5c7a', text: 'OpenAI rejected this key. Replace it to keep using Chef.' },
};

// ── API key ──────────────────────────────────────────────────────────────────
export function ApiKeyPage() {
  const { me, setApiKey } = useAuth();
  const navigate = useNavigate();
  const [view, setView] = useState<ApiKeyView | null>(me?.api_key ?? null);
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState<'save' | 'validate' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const setup = !!me && pendingStep(me) === '/settings/api-key';

  useEffect(() => { api.apiKey().then(setView).catch(() => undefined); }, []);

  const apply = (v: ApiKeyView) => { setView(v); setApiKey(v); };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy('save'); setError(null); setNotice(null);
    try {
      const v = await api.saveApiKey(key.trim());
      setKey('');
      apply(v);
      if (setup) navigate('/app', { replace: true });
      else setNotice('Your key was saved and encrypted.');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const validate = async () => {
    setBusy('validate'); setError(null); setNotice(null);
    try { apply(await api.validateApiKey()); setNotice('Key checked with OpenAI.'); } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  };

  const remove = async () => {
    if (!window.confirm('Remove your OpenAI API key? Chef can’t run until you add one again.')) return;
    setBusy('remove'); setError(null); setNotice(null);
    try { apply(await api.removeApiKey()); setNotice('Your key was removed.'); } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  };

  if (me?.user.role === 'admin') {
    return (
      <>
        <PageHeader title="API key" subtitle="Administrator accounts use the platform’s OpenAI key configured on the server." />
        <Notice tone="success">Your runs use the platform key. No personal key is needed, and it is never shown in the browser.</Notice>
      </>
    );
  }

  const status = view?.status ? KEY_STATUS[view.status] : null;
  return (
    <>
      <PageHeader title={setup ? 'Connect your OpenAI key' : 'API key'}
        subtitle="Chef runs its agents with your own OpenAI API key. Usage is billed to your OpenAI account." />
      <div className="grid gap-5 lg:grid-cols-[1fr_340px]">
        <Card title={view?.configured ? 'Replace your key' : 'Add your key'}
          subtitle={<>Create one at <a href="https://platform.openai.com/api-keys" target="_blank" rel="noreferrer noopener" className="text-ion hover:underline">platform.openai.com/api-keys</a>.</>}>
          <form onSubmit={save} className="space-y-4">
            {error && <Notice tone="error">{error}</Notice>}
            {notice && <Notice tone="success">{notice}</Notice>}
            {setup && view?.status === 'invalid' && <Notice tone="warning">OpenAI rejected your saved key. Add a working key to continue.</Notice>}
            <Field label="OpenAI API key" type="password" autoComplete="off" spellCheck={false} enterKeyHint="done" placeholder="sk-…" value={key}
              onChange={(e) => setKey(e.target.value)} hint="We check it with a free request to OpenAI before saving." />
            <Button type="submit" busy={busy === 'save'} disabled={key.trim().length < 20}>{view?.configured ? 'Replace key' : 'Save key'}</Button>
          </form>
        </Card>
        <div className="space-y-5">
          <Card title="Status">
            {view?.configured && status ? (
              <div className="space-y-3 text-sm">
                <div className="flex items-center justify-between gap-3"><span className="text-haze">Key</span><span className="font-mono text-signal">sk-{view.hint}</span></div>
                <div className="flex items-center justify-between gap-3"><span className="text-haze">Status</span><Pill color={status.color}>{status.label}</Pill></div>
                <div className="flex items-center justify-between gap-3"><span className="text-haze">Last checked</span><span className="text-signal">{fmtDateTime(view.last_validated_at)}</span></div>
                <p className="text-xs text-dim">{status.text}</p>
                <div className="flex gap-2 pt-1">
                  <Button variant="ghost" busy={busy === 'validate'} onClick={validate}>Check again</Button>
                  <Button variant="danger" busy={busy === 'remove'} onClick={remove}><Trash2 size={14} /> Remove</Button>
                </div>
              </div>
            ) : (
              <p className="flex items-center gap-2 text-sm text-haze"><KeyRound size={15} className="text-dim" /> No key saved.</p>
            )}
          </Card>
          <Card title="How your key is protected">
            <ul className="space-y-2 text-sm text-haze">
              <li className="flex gap-2"><ShieldCheck size={15} className="mt-0.5 shrink-0 text-mint" /> Encrypted with AES-256-GCM before it’s stored.</li>
              <li className="flex gap-2"><ShieldCheck size={15} className="mt-0.5 shrink-0 text-mint" /> Never sent back to your browser; only the last four characters are shown.</li>
              <li className="flex gap-2"><ShieldCheck size={15} className="mt-0.5 shrink-0 text-mint" /> Used only for your own runs and voice requests.</li>
            </ul>
          </Card>
        </div>
      </div>
    </>
  );
}

// ── Projects ─────────────────────────────────────────────────────────────────
export function ProjectsPage() {
  const navigate = useNavigate();
  const [q, setQ] = useState('');
  const [projects, setProjects] = useState<ProjectCard[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (query: string) => {
    try { setProjects(await api.projects(query)); setError(null); } catch (e) { setError(errorMessage(e)); }
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => load(q), q ? 250 : 0);
    return () => window.clearTimeout(t);
  }, [q, load]);

  const remove = async (p: ProjectCard) => {
    if (!window.confirm(`Delete “${p.name}” and all of its files? This cannot be undone.`)) return;
    try { await api.deleteProject(p.id); load(q); } catch (e) { setError(errorMessage(e)); }
  };

  return (
    <>
      <PageHeader title="My projects" subtitle="Everything you’ve built. Open a project to review its files or ask for changes."
        action={<Link to="/app" className="btn-primary rounded-xl px-4 py-2.5 text-sm">New project</Link>} />
      <div className="relative mb-5 max-w-md">
        <Search size={16} className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-dim" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search projects" aria-label="Search projects" inputMode="search" enterKeyHint="search"
          className="w-full rounded-xl border border-line bg-void/60 py-2.5 pr-3 pl-10 text-sm text-signal placeholder:text-dim focus:border-ion/50 focus:outline-none" />
      </div>
      {error && <div className="mb-4"><Notice tone="error">{error}</Notice></div>}
      {projects === null ? <p className="text-sm text-dim">Loading projects…</p> : projects.length === 0 ? (
        <EmptyState icon={<FolderGit2 size={22} />} title={q ? 'No projects match your search' : 'No projects yet'}>
          {!q && <>Describe what you want in the <Link to="/app" className="text-ion hover:underline">workspace</Link> and Chef’s agents will build it.</>}
        </EmptyState>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {projects.map((p) => {
            const st = p.running ? STATUS_META.running : p.last_status ? STATUS_META[p.last_status] : null;
            return (
              <li key={p.id} className="group glass relative rounded-2xl transition-colors hover:border-ion/30">
                <button onClick={() => navigate(`/app?project=${p.id}`)} className="block w-full p-5 text-left">
                  <div className="flex items-start justify-between gap-3 pr-6">
                    <h2 className="font-medium text-signal">{p.name}</h2>
                  </div>
                  <p className="mt-1 line-clamp-2 min-h-[2.5rem] text-sm text-haze">{p.description || 'No description yet.'}</p>
                  {p.techstack && <p className="mt-3 truncate font-mono text-xs text-dim">{p.techstack}</p>}
                  <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-dim">
                    {st && <Pill color={st.color}>{st.label}</Pill>}
                    <span>{p.file_count} files · {p.run_count} run{p.run_count === 1 ? '' : 's'} · {timeAgo(p.updated_at)}</span>
                  </div>
                </button>
                <button onClick={() => remove(p)} aria-label={`Delete ${p.name}`}
                  className="absolute top-4 right-4 rounded-md p-1 text-dim opacity-0 transition-opacity group-hover:opacity-100 touch:opacity-100 hover:text-rose focus-visible:opacity-100">
                  <Trash2 size={15} />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

// ── Profile ──────────────────────────────────────────────────────────────────
export function ProfilePage() {
  const { user, setUser, me } = useAuth();
  const [name, setName] = useState(user?.full_name ?? '');
  const [usage, setUsage] = useState<MyUsage | null>(null);
  const [msg, setMsg] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { api.myUsage().then(setUsage).catch(() => undefined); }, []);
  if (!user) return null;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setMsg(null);
    try { setUser((await api.updateProfile(name)).user); setMsg({ tone: 'success', text: 'Profile updated.' }); }
    catch (err) { setMsg({ tone: 'error', text: errorMessage(err) }); }
    finally { setBusy(false); }
  };

  const finished = usage ? Object.entries(usage.runs).reduce((a, [, n]) => a + (n ?? 0), 0) : 0;
  return (
    <>
      <PageHeader title="Profile" subtitle="Your details and recent activity." />
      <div className="grid gap-5 lg:grid-cols-[1fr_1fr]">
        <Card title="Personal details">
          <form onSubmit={save} className="space-y-4">
            {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}
            <Field label="Full name" value={name} maxLength={120} autoCapitalize="words" enterKeyHint="done" onChange={(e) => setName(e.target.value)} autoComplete="name" />
            <Field label="Email" value={user.email} readOnly disabled hint="Email changes aren’t available yet." />
            <Button type="submit" busy={busy} disabled={name.trim().length < 2 || name.trim() === user.full_name}>Save</Button>
          </form>
        </Card>
        <Card title="Account">
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 text-sm">
            <dt className="text-haze">Role</dt><dd className="text-signal">{user.role === 'admin' ? 'Administrator' : 'Member'}</dd>
            <dt className="text-haze">Member since</dt><dd className="text-signal">{fmtDate(user.created_at)}</dd>
            <dt className="text-haze">Last sign-in</dt><dd className="text-signal">{fmtDateTime(user.last_login_at)}</dd>
            <dt className="text-haze">Email</dt>
            <dd className="text-signal">{user.email_verified ? 'Verified' : me?.email_verification.available ? <Link to="/verify-email" className="text-ion hover:underline">Not verified</Link> : 'Not verified'}</dd>
            <dt className="text-haze">OpenAI key</dt>
            <dd className="text-signal">{me?.api_key.mode === 'platform' ? 'Platform key' : me?.api_key.configured ? `sk-${me.api_key.hint}` : <Link to="/settings/api-key" className="text-ion hover:underline">Not set</Link>}</dd>
          </dl>
        </Card>
        <Card title="Last 30 days" className="lg:col-span-2">
          {usage ? (
            <dl className="grid grid-cols-2 gap-5 sm:grid-cols-4">
              {[['Projects', fmtInt(usage.projects)], ['Runs', fmtInt(finished)], ['Input tokens', fmtInt(usage.input_tokens)], ['Output tokens', fmtInt(usage.output_tokens)]].map(([k, v]) => (
                <div key={k}><dt className="text-xs text-haze">{k}</dt><dd className="mt-1 text-2xl font-semibold tracking-tight text-signal">{v}</dd></div>
              ))}
            </dl>
          ) : <p className="text-sm text-dim">Loading…</p>}
        </Card>
      </div>
    </>
  );
}

// ── Account & security ───────────────────────────────────────────────────────
export function AccountPage() {
  const { user, setUser, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const forced = !!user?.must_change_password;
  const [pw, setPw] = useState({ current: '', next: '', confirm: '' });
  const [pwMsg, setPwMsg] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [delPw, setDelPw] = useState('');
  const [delErr, setDelErr] = useState<string | null>(null);

  if (!user) return null;
  const strong = passwordChecks(pw.next).every((c) => c.ok);
  const mismatch = pw.confirm.length > 0 && pw.confirm !== pw.next;

  const change = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setPwMsg(null);
    try {
      const r = await api.changePassword(pw.current, pw.next, pw.confirm);
      setUser(r.user);
      setPw({ current: '', next: '', confirm: '' });
      if (forced || location.pathname === '/account/password') navigate(r.user.role === 'admin' ? '/admin' : '/app', { replace: true });
      else setPwMsg({ tone: 'success', text: 'Password changed. Your other sessions were signed out.' });
    } catch (err) {
      setPwMsg({ tone: 'error', text: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  };

  const remove = async (e: FormEvent) => {
    e.preventDefault();
    if (!window.confirm('Permanently delete your account, projects and files? This cannot be undone.')) return;
    try { await api.deleteAccount(delPw); await logout(); navigate('/', { replace: true }); } catch (err) { setDelErr(errorMessage(err)); }
  };

  return (
    <>
      <PageHeader title={forced ? 'Set a new password' : 'Account & security'}
        subtitle={forced ? 'Your account was created with an initial password. Choose your own before continuing.' : 'Password and account controls.'} />
      <div className="grid gap-5 lg:grid-cols-[1fr_1fr]">
        <Card title="Change password" subtitle="Changing your password signs out your other sessions.">
          <form onSubmit={change} className="space-y-4">
            {pwMsg && <Notice tone={pwMsg.tone}>{pwMsg.text}</Notice>}
            <Field label="Current password" type="password" autoComplete="current-password" enterKeyHint="next" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
            <div>
              <Field label="New password" type="password" autoComplete="new-password" enterKeyHint="next" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
              {pw.next && <PasswordChecklist password={pw.next} />}
            </div>
            <Field label="Confirm new password" type="password" autoComplete="new-password" enterKeyHint="done" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })}
              error={mismatch ? 'The passwords don’t match.' : null} />
            <Button type="submit" busy={busy} disabled={!pw.current || !strong || !pw.confirm || mismatch}>Change password</Button>
          </form>
        </Card>
        {!forced && (
          <Card title="Delete account" subtitle="Removes your account, projects, generated files and usage history.">
            <form onSubmit={remove} className="space-y-4">
              {delErr && <Notice tone="error">{delErr}</Notice>}
              <Field label="Confirm with your password" type="password" autoComplete="current-password" enterKeyHint="done" value={delPw} onChange={(e) => setDelPw(e.target.value)} />
              <Button type="submit" variant="danger" disabled={!delPw}><Trash2 size={14} /> Delete my account</Button>
            </form>
          </Card>
        )}
      </div>
    </>
  );
}
