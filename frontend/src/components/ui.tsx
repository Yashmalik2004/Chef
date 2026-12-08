import { AlertTriangle, CheckCircle2, Eye, EyeOff, Info, Loader2 } from 'lucide-react';
import { useId, useState, type InputHTMLAttributes, type ReactNode } from 'react';

export function Card({ title, subtitle, action, children, className = '' }: {
  title?: ReactNode; subtitle?: ReactNode; action?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={`glass min-w-0 rounded-2xl p-5 sm:p-6 ${className}`}>
      {(title || action) && (
        <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-[15px] font-semibold tracking-tight text-signal">{title}</h2>}
            {subtitle && <p className="mt-1 text-sm text-haze">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, action }: { title: string; subtitle?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-[clamp(1.4rem,3vw,1.85rem)] font-semibold tracking-[-0.03em] text-signal">{title}</h1>
        {subtitle && <p className="mt-1.5 max-w-[68ch] text-sm text-haze">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: ReactNode;
  error?: string | null;
}

export function Field({ label, hint, error, type = 'text', className = '', ...rest }: FieldProps) {
  const id = useId();
  const [reveal, setReveal] = useState(false);
  const isSecret = type === 'password';
  // Emails, passwords and keys must reach the server exactly as typed: no capitals or corrections.
  const literal = isSecret || type === 'email';
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-[13px] font-medium text-haze">{label}</label>
      <div className="relative">
        <input
          id={id}
          type={isSecret && reveal ? 'text' : type}
          aria-invalid={!!error}
          aria-describedby={hint || error ? `${id}-d` : undefined}
          {...(literal ? { autoCapitalize: 'none', autoCorrect: 'off', spellCheck: false } : {})}
          className={`w-full rounded-xl border bg-void/60 px-3.5 py-2.5 text-[15px] text-signal placeholder:text-dim transition-colors focus:border-ion/50 focus:outline-none ${error ? 'border-rose/50' : 'border-line'} ${isSecret ? 'pr-11' : ''}`}
          {...rest}
        />
        {isSecret && (
          <button type="button" onClick={() => setReveal((r) => !r)} className="absolute inset-y-0 right-0 flex w-11 items-center justify-center text-dim hover:text-signal"
            aria-label={reveal ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}>
            {reveal ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        )}
      </div>
      {(error || hint) && <p id={`${id}-d`} className={`mt-1.5 text-xs ${error ? 'text-rose' : 'text-dim'}`}>{error || hint}</p>}
    </div>
  );
}

export function Button({ children, busy, variant = 'primary', className = '', ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  busy?: boolean; variant?: 'primary' | 'ghost' | 'danger';
}) {
  const look = variant === 'primary' ? 'btn-primary' : variant === 'danger'
    ? 'border border-rose/40 bg-rose/10 text-rose hover:bg-rose/20' : 'btn-ghost';
  return (
    <button {...rest} disabled={busy || rest.disabled}
      className={`${look} inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${className}`}>
      {busy && <Loader2 size={15} className="animate-spin" />}
      {children}
    </button>
  );
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'success' | 'warning' | 'error'; children: ReactNode }) {
  const map = {
    info: { cls: 'border-ion/25 bg-ion/[0.06]', icon: <Info size={16} className="text-ion" /> },
    success: { cls: 'border-mint/30 bg-mint/[0.07]', icon: <CheckCircle2 size={16} className="text-mint" /> },
    warning: { cls: 'border-amber/30 bg-amber/[0.07]', icon: <AlertTriangle size={16} className="text-amber" /> },
    error: { cls: 'border-rose/30 bg-rose/[0.07]', icon: <AlertTriangle size={16} className="text-rose" /> },
  }[tone];
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={`flex items-start gap-3 rounded-xl border px-4 py-3 text-sm text-signal ${map.cls}`}>
      <span className="mt-0.5 shrink-0">{map.icon}</span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/** A status chip: color is never the only signal (icon dot + label). */
export function Pill({ color, children }: { color: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-0.5 text-xs text-signal">
      <span className="h-1.5 w-1.5 rounded-full" style={{ background: color }} aria-hidden />
      {children}
    </span>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; label: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex max-w-full flex-wrap gap-0.5 rounded-xl border border-line bg-void/50 p-1">
      {options.map((o) => (
        <button key={o.value} role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={`shrink-0 whitespace-nowrap rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${value === o.value ? 'bg-ion/15 text-signal ring-1 ring-ion/30' : 'text-haze hover:text-signal'}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-line px-6 py-10 text-center">
      {icon && <div className="mb-3 flex justify-center text-dim">{icon}</div>}
      <p className="text-sm font-medium text-signal">{title}</p>
      {children && <div className="mx-auto mt-1.5 max-w-[48ch] text-sm text-haze">{children}</div>}
    </div>
  );
}

export const fmtInt = (n: number) => n.toLocaleString();
export const fmtCompact = (n: number) => (n >= 10_000 ? Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(n) : n.toLocaleString());
export const fmtDate = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' }) : '—');
export const fmtDateTime = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '—');

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : 'Something went wrong.';
}
