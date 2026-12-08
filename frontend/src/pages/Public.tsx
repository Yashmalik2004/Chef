import { motion } from 'framer-motion';
import { ArrowRight, Check, KeyRound, Lock, Mic, ShieldCheck, Workflow } from 'lucide-react';
import { lazy, Suspense, useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { ChefMark } from '../components/Rail';
import { Button, Field, Notice, errorMessage } from '../components/ui';
import { AGENTS } from '../lib/agents';
import { api } from '../lib/api';
import { pendingStep, useAuth } from '../lib/auth';

const CoreScene = lazy(() => import('../components/CoreScene'));

function Core({ mode = 'idle' as const }) {
  return (
    <Suspense fallback={<div className="h-full w-full" />}>
      <CoreScene mode={mode} color="#3be8ff" analyserRef={{ current: null }} reduced={false} />
    </Suspense>
  );
}

function TopBar() {
  const { status } = useAuth();
  return (
    <header className="relative z-10 mx-auto flex h-16 w-full max-w-[1180px] items-center gap-3 px-5 sm:px-8">
      <Link to="/" className="flex items-center gap-2.5"><ChefMark size={26} /><span className="text-[17px] font-semibold tracking-tight">Chef</span></Link>
      <nav className="ml-auto flex items-center gap-2 text-sm">
        {status === 'authenticated' ? (
          <Link to="/app" className="btn-primary rounded-xl px-4 py-2">Open workspace</Link>
        ) : (
          <>
            <Link to="/login" className="rounded-xl px-3 py-2 text-haze hover:text-signal">Sign in</Link>
            <Link to="/register" className="btn-primary rounded-xl px-4 py-2">Create account</Link>
          </>
        )}
      </nav>
    </header>
  );
}

export function Landing() {
  const features = [
    { icon: <Workflow size={18} />, title: 'A real agent pipeline', text: 'Planner, Architect, Coder and Validator run as a LangGraph workflow. You watch every handoff, task and repair as it happens.' },
    { icon: <ShieldCheck size={18} />, title: 'Validated before you see it', text: 'Static checks and an integration review catch broken imports, syntax errors and missing files, then route repairs back to the coder.' },
    { icon: <Mic size={18} />, title: 'Talk to it', text: 'Describe a project or a change out loud. Chef transcribes, builds, and can read the result back to you.' },
    { icon: <Lock size={18} />, title: 'Your workspace, your key', text: 'Projects are private to your account. Your OpenAI key is encrypted at rest and only ever used for your own runs.' },
  ];
  return (
    <div className="ambient min-h-full overflow-y-auto">
      <div className="grid-floor pointer-events-none fixed inset-0" />
      <TopBar />
      <main className="relative z-10 mx-auto w-full max-w-[1180px] px-5 pb-20 sm:px-8">
        <section className="grid items-center gap-6 pt-6 lg:grid-cols-[1.05fr_1fr] lg:pt-14">
          <div>
            <p className="mb-4 inline-flex items-center gap-2 rounded-full border border-line bg-white/[0.02] px-3 py-1 text-xs text-haze">
              <span className="h-1.5 w-1.5 rounded-full bg-mint shadow-[0_0_8px_#4ade9b]" /> Multi-agent AI coding assistant
            </p>
            <h1 className="text-[clamp(2rem,5.6vw,4.1rem)] leading-[1.02] font-semibold tracking-[-0.045em] text-balance">
              Describe the software.<br /><span className="bg-gradient-to-r from-ion via-arc to-nebula bg-clip-text text-transparent">Four agents build it.</span>
            </h1>
            <p className="mt-5 max-w-[52ch] text-[16px] leading-relaxed text-haze">
              Chef plans, architects, writes and checks a complete project, then keeps refining it as you ask for changes, by text or by voice.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link to="/register" className="btn-primary inline-flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-medium">Start building <ArrowRight size={16} /></Link>
              <Link to="/login" className="btn-ghost inline-flex items-center gap-2 rounded-xl px-5 py-3 text-sm">I have an account</Link>
            </div>
            <p className="mt-4 flex items-center gap-2 text-xs text-dim"><KeyRound size={13} /> You’ll connect your own OpenAI API key after signing up.</p>
          </div>
          <div className="relative h-[clamp(240px,45dvh,460px)] short:h-[220px]"><Core /></div>
        </section>

        <section aria-labelledby="pipeline" className="mt-10">
          <h2 id="pipeline" className="sr-only">How Chef works</h2>
          <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {AGENTS.map((a, i) => (
              <motion.li key={a.id} initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true }} transition={{ delay: i * 0.08 }}
                className="glass rounded-2xl p-5">
                <div className="flex items-center gap-2.5">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: a.color, boxShadow: `0 0 12px ${a.color}` }} />
                  <span className="text-xs text-dim">0{i + 1}</span>
                  <span className="font-medium">{a.name}</span>
                </div>
                <p className="mt-2.5 text-sm leading-relaxed text-haze">{a.role}</p>
              </motion.li>
            ))}
          </ol>
        </section>

        <section className="mt-14 grid gap-x-10 gap-y-8 sm:grid-cols-2">
          {features.map((f) => (
            <div key={f.title} className="flex gap-4">
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-line bg-ion/[0.06] text-ion">{f.icon}</span>
              <div>
                <h3 className="font-medium text-signal">{f.title}</h3>
                <p className="mt-1 text-sm leading-relaxed text-haze">{f.text}</p>
              </div>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
}

function AuthFrame({ title, subtitle, children, footer }: { title: string; subtitle: ReactNode; children: ReactNode; footer: ReactNode }) {
  return (
    <div className="ambient min-h-full overflow-y-auto">
      <div className="grid-floor pointer-events-none fixed inset-0" />
      <TopBar />
      <main className="relative z-10 mx-auto grid w-full max-w-[1080px] items-center gap-8 px-5 pt-4 pb-16 sm:px-8 lg:grid-cols-[1fr_440px] lg:pt-12">
        <div className="relative hidden h-[460px] lg:block"><Core /></div>
        <div className="glass rounded-3xl p-6 sm:p-8">
          <h1 className="text-2xl font-semibold tracking-[-0.03em]">{title}</h1>
          <p className="mt-1.5 text-sm text-haze">{subtitle}</p>
          <div className="mt-6">{children}</div>
          <div className="mt-6 border-t border-line pt-5 text-sm text-haze">{footer}</div>
        </div>
      </main>
    </div>
  );
}

export function Login() {
  const { accept } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api.login(email, password);
      setPassword('');
      accept(me);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(pendingStep(me) ?? (from && from !== '/login' ? from : me.user.role === 'admin' ? '/admin' : '/app'), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthFrame title="Welcome back" subtitle="Sign in to your Chef workspace."
      footer={<>New to Chef? <Link to="/register" className="text-ion hover:underline">Create an account</Link></>}>
      <form onSubmit={submit} className="space-y-4" noValidate>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="Email" type="email" autoComplete="email" enterKeyHint="next" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Field label="Password" type="password" autoComplete="current-password" enterKeyHint="go" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <Button type="submit" busy={busy} className="w-full" disabled={!email || !password}>Sign in</Button>
      </form>
    </AuthFrame>
  );
}

/** Mirrors the server's policy so people see problems before submitting. The server stays authoritative. */
export function passwordChecks(password: string) {
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(password)).length;
  return [
    { ok: password.length >= 8, label: 'At least 8 characters' },
    { ok: password.length >= 16 || classes >= 3, label: 'Three of: lowercase, uppercase, number, symbol (or 16+ characters)' },
  ];
}

export function PasswordChecklist({ password }: { password: string }) {
  const checks = passwordChecks(password);
  return (
    <ul className="mt-2 space-y-1" aria-label="Password requirements">
      {checks.map((c) => (
        <li key={c.label} className={`flex items-center gap-2 text-xs ${c.ok ? 'text-mint' : 'text-dim'}`}>
          <Check size={13} className={c.ok ? 'opacity-100' : 'opacity-30'} aria-hidden />
          <span>{c.label}<span className="sr-only">{c.ok ? ' (met)' : ' (not met)'}</span></span>
        </li>
      ))}
    </ul>
  );
}

export function Register() {
  const { accept } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ full_name: '', email: '', password: '', confirm_password: '' });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email);
  const strong = useMemo(() => passwordChecks(form.password).every((c) => c.ok), [form.password]);
  const mismatch = form.confirm_password.length > 0 && form.confirm_password !== form.password;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api.register(form);
      accept(me);
      navigate(pendingStep(me) ?? '/app', { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthFrame title="Create your account" subtitle="Your projects stay private to your account."
      footer={<>Already have an account? <Link to="/login" className="text-ion hover:underline">Sign in</Link></>}>
      <form onSubmit={submit} className="space-y-4" noValidate>
        {error && <Notice tone="error">{error}</Notice>}
        <Field label="Full name" autoComplete="name" autoCapitalize="words" enterKeyHint="next" required maxLength={120} value={form.full_name} onChange={set('full_name')} />
        <Field label="Email" type="email" autoComplete="email" enterKeyHint="next" required value={form.email} onChange={set('email')}
          error={form.email && !emailValid ? 'Enter a valid email address.' : null} />
        <div>
          <Field label="Password" type="password" autoComplete="new-password" enterKeyHint="next" required maxLength={128} value={form.password} onChange={set('password')} />
          {form.password && <PasswordChecklist password={form.password} />}
        </div>
        <Field label="Confirm password" type="password" autoComplete="new-password" enterKeyHint="go" required value={form.confirm_password} onChange={set('confirm_password')}
          error={mismatch ? 'The passwords don’t match.' : null} />
        <Button type="submit" busy={busy} className="w-full"
          disabled={!form.full_name.trim() || !emailValid || !strong || !form.confirm_password || mismatch}>Create account</Button>
      </form>
    </AuthFrame>
  );
}

export function VerifyEmail() {
  const [params] = useSearchParams();
  const token = params.get('token');
  const { status, me, refresh } = useAuth();
  const [state, setState] = useState<'idle' | 'verifying' | 'done' | 'error'>(token ? 'verifying' : 'idle');
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (!token) return;
    api.verifyEmail(token)
      .then(() => { setState('done'); refresh(); })
      .catch((e) => { setState('error'); setMessage(errorMessage(e)); });
  }, [token, refresh]);

  const resend = async () => {
    try {
      const r = await api.resendVerification();
      setMessage(r.sent ? 'A new verification link is on its way.' : r.reason === 'already_verified' ? 'Your email is already verified.' : 'Email delivery isn’t configured on this server.');
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };

  return (
    <AuthFrame title="Verify your email" subtitle={me ? `We sent a link to ${me.user.email}.` : 'Confirm your email address to continue.'}
      footer={<Link to={status === 'authenticated' ? '/app' : '/login'} className="text-ion hover:underline">Continue to Chef</Link>}>
      <div className="space-y-4">
        {state === 'verifying' && <Notice>Verifying your link…</Notice>}
        {state === 'done' && <Notice tone="success">Your email address is verified.</Notice>}
        {state === 'error' && <Notice tone="error">{message}</Notice>}
        {state === 'idle' && <p className="text-sm text-haze">Open the link in the email to verify your address. It expires after 24 hours.</p>}
        {status === 'authenticated' && !me?.user.email_verified && (
          <Button variant="ghost" onClick={resend}>Send a new link</Button>
        )}
        {state !== 'error' && message && <Notice>{message}</Notice>}
      </div>
    </AuthFrame>
  );
}

export function NotFound() {
  return (
    <div className="ambient flex h-full flex-col items-center justify-center gap-4 px-6 text-center">
      <ChefMark size={40} />
      <h1 className="text-xl font-semibold">This page doesn’t exist</h1>
      <Link to="/" className="text-ion hover:underline">Back to Chef</Link>
    </div>
  );
}

