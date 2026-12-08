import { FolderGit2, KeyRound, LayoutDashboard, LogOut, Plus, Settings2, Trash2, UserRound } from 'lucide-react';
import { useId } from 'react';
import { Link } from 'react-router-dom';
import { STATUS_META, timeAgo } from '../lib/format';
import type { ProjectCard } from '../lib/types';

interface Props {
  projects: ProjectCard[];
  currentId: string | null;
  loading: boolean;
  onOpen: (id: string) => void;
  onNew: () => void;
  onDelete: (p: ProjectCard) => void;
  onSettings: () => void;
  serverOnline: boolean | null;
  openaiReady: boolean;
  account?: { name: string; email: string; isAdmin: boolean; onLogout: () => void };
}

export function ChefMark({ size = 30 }: { size?: number }) {
  // Unique gradient id: a duplicate id inside a hidden copy of the rail would blank this one.
  const id = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3be8ff" /><stop offset="1" stopColor="#9b6bff" />
        </linearGradient>
      </defs>
      <polygon points="16,2 28,9 28,23 16,30 4,23 4,9" fill="none" stroke={`url(#${id})`} strokeWidth="1.6" />
      <polygon points="16,9 22,12.5 22,19.5 16,23 10,19.5 10,12.5" fill={`url(#${id})`} opacity=".9" />
    </svg>
  );
}

export default function Rail(p: Props) {
  return (
    <nav className="flex h-full flex-col" aria-label="Projects">
      <div className="flex items-center gap-3 px-5 pt-5 pb-4">
        <ChefMark />
        <div className="leading-tight">
          <p className="text-[17px] font-semibold tracking-tight">Chef</p>
          <p className="text-xs text-haze">Multi-agent software engineer</p>
        </div>
      </div>

      <div className="px-4">
        <button onClick={p.onNew} className="btn-primary flex w-full items-center justify-center gap-2 rounded-xl py-2.5 text-sm">
          <Plus size={16} strokeWidth={2.5} /> New project
        </button>
      </div>

      <div className="mt-6 flex items-center justify-between px-5">
        <h2 className="text-[13px] font-medium text-haze">Your projects</h2>
        <Link to="/projects" className="text-xs text-dim hover:text-signal">View all ({p.projects.length})</Link>
      </div>

      <div className="mt-2 min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        {p.loading && !p.projects.length && <p className="px-2 py-4 text-sm text-dim">Loading projects…</p>}
        {!p.loading && !p.projects.length && (
          <div className="mx-2 mt-2 rounded-xl border border-dashed border-line px-4 py-5 text-sm text-haze">
            <FolderGit2 size={18} className="mb-2 text-dim" />
            Projects you build appear here. Open one to review its files or ask for changes.
          </div>
        )}
        <ul className="space-y-1">
          {p.projects.map((proj) => {
            const status = proj.last_status ? STATUS_META[proj.last_status] : null;
            const current = proj.id === p.currentId;
            return (
              <li key={proj.id} className="group relative">
                <button
                  onClick={() => p.onOpen(proj.id)}
                  aria-current={current ? 'page' : undefined}
                  className={`w-full rounded-xl px-3 py-2.5 text-left transition-colors ${current ? 'bg-ion/[0.08] ring-1 ring-ion/25' : 'hover:bg-white/[0.03]'}`}
                >
                  <div className="flex items-center gap-2 pr-6">
                    {status && <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: status.color }} title={status.label} />}
                    <span className="truncate text-sm font-medium text-signal">{proj.name}</span>
                  </div>
                  <p className="mt-0.5 truncate pl-3.5 text-xs text-dim">
                    {proj.file_count} files, {proj.run_count} run{proj.run_count === 1 ? '' : 's'}, {timeAgo(proj.updated_at)}
                  </p>
                </button>
                <button
                  onClick={() => p.onDelete(proj)}
                  className="absolute top-2.5 right-2 rounded-md p-1 text-dim opacity-0 transition-opacity group-hover:opacity-100 touch:opacity-100 hover:text-rose focus-visible:opacity-100"
                  aria-label={`Delete ${proj.name}`}
                >
                  <Trash2 size={14} />
                </button>
              </li>
            );
          })}
        </ul>
      </div>

      <div className="border-t border-line px-4 py-3">
        {p.account && (
          <div className="mb-1 space-y-0.5">
            {p.account.isAdmin && (
              <Link to="/admin" className="flex items-center gap-3 rounded-xl px-2 py-2 text-sm text-haze hover:bg-white/[0.03] hover:text-signal"><LayoutDashboard size={17} /> Admin dashboard</Link>
            )}
            <Link to="/profile" className="flex items-center gap-3 rounded-xl px-2 py-2 text-sm text-haze hover:bg-white/[0.03] hover:text-signal"><UserRound size={17} /> Account</Link>
            {!p.account.isAdmin && (
              <Link to="/settings/api-key" className="flex items-center gap-3 rounded-xl px-2 py-2 text-sm text-haze hover:bg-white/[0.03] hover:text-signal"><KeyRound size={17} /> API key</Link>
            )}
          </div>
        )}
        <button onClick={p.onSettings} className="flex w-full items-center gap-3 rounded-xl px-2 py-2 text-sm text-haze hover:bg-white/[0.03] hover:text-signal">
          <Settings2 size={17} /> Settings
          <span className="ml-auto flex items-center gap-1.5 text-xs">
            <span className={`h-1.5 w-1.5 rounded-full ${p.serverOnline === false ? 'bg-rose' : p.openaiReady ? 'bg-mint' : 'bg-amber'}`} />
            {p.serverOnline === false ? 'Offline' : p.openaiReady ? 'Online' : 'No API key'}
          </span>
        </button>
        {p.account && (
          <div className="mt-2 flex items-center gap-2 border-t border-line px-2 pt-3">
            <div className="min-w-0 flex-1 leading-tight">
              <p className="truncate text-sm font-medium text-signal">{p.account.name}</p>
              <p className="truncate text-xs text-dim">{p.account.isAdmin ? 'Administrator' : p.account.email}</p>
            </div>
            <button onClick={p.account.onLogout} className="rounded-lg p-2 text-haze hover:bg-white/[0.04] hover:text-signal" aria-label="Sign out" title="Sign out"><LogOut size={16} /></button>
          </div>
        )}
      </div>
    </nav>
  );
}
