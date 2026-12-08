import { AnimatePresence, motion } from 'framer-motion';
import {
  Activity, BarChart3, Bot, FolderGit2, Gauge, KeyRound, LayoutDashboard, LogOut, Menu, Settings, Shield, Sparkles, UserRound, Users,
} from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import { ChefMark } from './Rail';

interface Item { to: string; label: string; icon: ReactNode; end?: boolean }

const MAIN: Item[] = [
  { to: '/app', label: 'Workspace', icon: <Sparkles size={17} /> },
  { to: '/projects', label: 'My projects', icon: <FolderGit2 size={17} /> },
];
const ACCOUNT: Item[] = [
  { to: '/profile', label: 'Profile', icon: <UserRound size={17} /> },
  { to: '/settings/api-key', label: 'API key', icon: <KeyRound size={17} /> },
  { to: '/account', label: 'Account & security', icon: <Shield size={17} /> },
];
const ADMIN: Item[] = [
  { to: '/admin', label: 'Overview', icon: <LayoutDashboard size={17} />, end: true },
  { to: '/admin/registrations', label: 'User analytics', icon: <BarChart3 size={17} /> },
  { to: '/admin/users', label: 'User management', icon: <Users size={17} /> },
  { to: '/admin/usage', label: 'Platform usage', icon: <Gauge size={17} /> },
  { to: '/admin/agents', label: 'Agent executions', icon: <Bot size={17} /> },
  { to: '/admin/activity', label: 'Activity', icon: <Activity size={17} /> },
  { to: '/admin/settings', label: 'Admin settings', icon: <Settings size={17} /> },
];

function Section({ title, items, onNavigate }: { title?: string; items: Item[]; onNavigate: () => void }) {
  return (
    <div className="mt-5 first:mt-0">
      {title && <p className="px-3 pb-1.5 text-[11px] font-semibold tracking-[0.12em] text-dim uppercase">{title}</p>}
      <ul className="space-y-0.5">
        {items.map((it) => (
          <li key={it.to}>
            <NavLink to={it.to} end={it.end} onClick={onNavigate}
              className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition-colors ${isActive ? 'bg-ion/[0.09] text-signal ring-1 ring-ion/25' : 'text-haze hover:bg-white/[0.03] hover:text-signal'}`}>
              {it.icon}{it.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function UserBadge({ compact = false }: { compact?: boolean }) {
  const { user } = useAuth();
  if (!user) return null;
  const initials = user.full_name.split(/\s+/).map((p) => p[0]).slice(0, 2).join('').toUpperCase();
  return (
    <div className="flex min-w-0 items-center gap-3">
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-ion/30 to-nebula/30 text-xs font-semibold text-signal ring-1 ring-line" aria-hidden>{initials}</span>
      {!compact && (
        <div className="min-w-0 leading-tight">
          <p className="truncate text-sm font-medium text-signal">{user.full_name}</p>
          <p className="truncate text-xs text-dim">{user.role === 'admin' ? 'Administrator' : user.email}</p>
        </div>
      )}
    </div>
  );
}

function Nav({ onNavigate }: { onNavigate: () => void }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <nav className="flex h-full flex-col" aria-label="Main">
      <div className="flex items-center gap-3 px-5 pt-5 pb-5">
        <ChefMark />
        <div className="leading-tight">
          <p className="text-[17px] font-semibold tracking-tight">Chef</p>
          <p className="text-xs text-haze">Multi-agent software engineer</p>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3">
        <Section items={MAIN} onNavigate={onNavigate} />
        <Section title="Account" items={user?.role === 'admin' ? ACCOUNT.filter((i) => i.to !== '/settings/api-key') : ACCOUNT} onNavigate={onNavigate} />
        {user?.role === 'admin' && <Section title="Admin" items={ADMIN} onNavigate={onNavigate} />}
      </div>
      <div className="flex items-center gap-2 border-t border-line px-4 py-3">
        <div className="min-w-0 flex-1"><UserBadge /></div>
        <button onClick={async () => { await logout(); navigate('/login'); }} className="rounded-lg p-2 text-haze hover:bg-white/[0.04] hover:text-signal" aria-label="Sign out" title="Sign out">
          <LogOut size={17} />
        </button>
      </div>
    </nav>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="ambient flex h-full">
      <div className="grid-floor pointer-events-none fixed inset-0" />
      <aside className="glass-quiet relative z-20 hidden w-[264px] shrink-0 border-y-0 border-l-0 lg:block">
        <Nav onNavigate={() => undefined} />
      </aside>
      <AnimatePresence>
        {open && (
          <>
            <motion.div className="fixed inset-0 z-30 bg-black/60 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setOpen(false)} />
            <motion.aside className="glass fixed inset-y-0 left-0 z-40 w-[min(284px,86vw)] pb-[env(safe-area-inset-bottom)] lg:hidden" initial={{ x: '-100%' }} animate={{ x: 0 }} exit={{ x: '-100%' }} transition={{ type: 'spring', damping: 30, stiffness: 300 }}>
              <Nav onNavigate={() => setOpen(false)} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>
      <main className="relative z-10 min-w-0 flex-1 overflow-y-auto">
        <header className="flex h-14 items-center gap-3 px-4 lg:hidden">
          <button onClick={() => setOpen(true)} className="rounded-lg p-2 text-haze hover:text-signal" aria-label="Open navigation"><Menu size={19} /></button>
          <ChefMark size={24} /><span className="font-semibold">Chef</span>
        </header>
        <div className="mx-auto w-full max-w-[1180px] px-4 pt-4 pb-[max(4rem,env(safe-area-inset-bottom))] sm:px-8 lg:pt-10">{children}</div>
      </main>
    </div>
  );
}
