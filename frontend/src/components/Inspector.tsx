import {
  Copy,
  AlertTriangle, ArrowRightLeft, CheckCircle2, ChevronRight, Download, FileCode2, FolderOpen,
  Loader2, RotateCcw, Wrench, XCircle,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { AGENT_BY_ID } from '../lib/agents';
import { api } from '../lib/api';
import { formatBytes, formatMs, STATUS_META, timeAgo } from '../lib/format';
import type { Report, RunState, TaskState, TimelineItem } from '../lib/runReducer';
import type { AgentId, Issue, Plan, ProjectDetail } from '../lib/types';

export type InspectorTab = 'activity' | 'tasks' | 'files' | 'plan' | 'checks' | 'runs';

const TABS: { id: InspectorTab; label: string }[] = [
  { id: 'activity', label: 'Activity' },
  { id: 'tasks', label: 'Tasks' },
  { id: 'files', label: 'Files' },
  { id: 'plan', label: 'Plan' },
  { id: 'checks', label: 'Checks' },
  { id: 'runs', label: 'Runs' },
];

interface Props {
  tab: InspectorTab;
  onTab: (t: InspectorTab) => void;
  run: RunState;
  liveForProject: boolean;
  project: ProjectDetail | null;
  selectedAgent: AgentId | null;
  onClearAgent: () => void;
  openFile: string | null;
  onOpenFile: (p: string | null) => void;
  onToast: (tone: 'info' | 'success' | 'error', text: string) => void;
  /** Open-folder is a local-development convenience for admins only. */
  canReveal?: boolean;
}

export default function Inspector(p: Props) {
  const live = p.liveForProject ? p.run : null;
  const plan: Plan | null = live?.plan ?? p.project?.plan ?? null;
  const contract = live?.contract ?? p.project?.integration_contract ?? '';
  const reports: Report[] = live?.reports.length ? live.reports : lastRunReports(p.project);
  const issueCount = reports.at(-1)?.issues.filter((i) => i.severity === 'error').length ?? 0;

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label="Project inspector">
      <div className="flex gap-0.5 overflow-x-auto border-b border-line px-2 pt-3 [scrollbar-width:none] sm:gap-1 sm:px-3 max-[359px]:[mask-image:linear-gradient(to_right,#000_82%,transparent)]" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={p.tab === t.id}
            onClick={(e) => { p.onTab(t.id); e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' }); }}
            className={`relative shrink-0 rounded-t-lg px-2 pt-1.5 pb-2.5 text-[13px] sm:px-3 font-medium transition-colors ${p.tab === t.id ? 'text-signal' : 'text-dim hover:text-haze'}`}>
            {t.label}
            {t.id === 'checks' && issueCount > 0 && <span className="ml-1.5 rounded-full bg-amber/15 px-1.5 text-[11px] text-amber">{issueCount}</span>}
            {p.tab === t.id && <span className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-gradient-to-r from-ion to-arc" />}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {p.tab === 'activity' && <Activity items={live?.timeline ?? []} agent={p.selectedAgent} onClear={p.onClearAgent} hasProject={!!p.project} />}
        {p.tab === 'tasks' && <Tasks tasks={live?.tasks ?? []} contract={contract} onOpenFile={(f) => { p.onOpenFile(f); p.onTab('files'); }} />}
        {p.tab === 'files' && <Files project={p.project} open={p.openFile} onOpen={p.onOpenFile} onToast={p.onToast} canReveal={p.canReveal} />}
        {p.tab === 'plan' && <PlanView plan={plan} />}
        {p.tab === 'checks' && <Checks reports={reports} onOpenFile={(f) => { p.onOpenFile(f); p.onTab('files'); }} />}
        {p.tab === 'runs' && <Runs project={p.project} />}
      </div>
    </section>
  );
}

function lastRunReports(project: ProjectDetail | null): Report[] {
  const last = project?.runs.filter((r) => r.status !== 'running').at(-1);
  if (!last || last.validation_passed === null) return [];
  return [{ round: last.repair_rounds, passed: !!last.validation_passed, summary: '', stage: 'review', issues: last.issues, ts: 0 }];
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="px-6 py-10 text-center text-sm leading-relaxed text-haze">{children}</div>;
}

// ── Activity ────────────────────────────────────────────────────────────────
const KIND_ICON = {
  activity: ChevronRight, handoff: ArrowRightLeft, success: CheckCircle2, warning: AlertTriangle, error: XCircle, retry: RotateCcw,
};

function Activity({ items, agent, onClear, hasProject }: { items: TimelineItem[]; agent: AgentId | null; onClear: () => void; hasProject: boolean }) {
  const shown = agent ? items.filter((i) => i.agent === agent) : items;
  if (!items.length) {
    return <Empty>{hasProject ? 'Live agent activity appears here while a run is in progress. Send a follow-up request to start one.' : 'Live agent activity appears here once you send a request.'}</Empty>;
  }
  return (
    <div className="px-4 py-4">
      {agent && (
        <div className="mb-3 flex items-center justify-between rounded-xl bg-white/[0.03] px-3 py-2 text-xs">
          <span style={{ color: AGENT_BY_ID[agent].color }}>Showing {AGENT_BY_ID[agent].name} only</span>
          <button onClick={onClear} className="text-haze hover:text-signal">Show all agents</button>
        </div>
      )}
      <ol className="relative space-y-0.5">
        {shown.map((i) => {
          const Icon = KIND_ICON[i.kind];
          const color = i.kind === 'error' ? '#ff5c7a' : i.kind === 'warning' || i.kind === 'retry' ? '#ffb547' : i.agent ? AGENT_BY_ID[i.agent].color : '#8fa0c2';
          return (
            <li key={i.id} className="flex gap-3 rounded-lg px-2 py-2 hover:bg-white/[0.02]">
              <Icon size={14} className="mt-1 shrink-0" style={{ color }} />
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-2">
                  <p className="text-[13px] leading-snug text-signal">
                    {i.agent && <span className="font-medium" style={{ color }}>{AGENT_BY_ID[i.agent].name} </span>}
                    {i.text}
                  </p>
                  <time className="shrink-0 font-mono text-[11px] text-dim">{new Date(i.ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</time>
                </div>
                {i.detail && <p className="mt-0.5 line-clamp-3 text-xs whitespace-pre-line text-haze">{i.detail}</p>}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

// ── Tasks ───────────────────────────────────────────────────────────────────
function Tasks({ tasks, contract, onOpenFile }: { tasks: TaskState[]; contract: string; onOpenFile: (f: string) => void }) {
  const [showContract, setShowContract] = useState(false);
  if (!tasks.length && !contract) return <Empty>The Architect’s task list appears here during a run.</Empty>;
  return (
    <div className="space-y-4 px-4 py-4">
      {contract && (
        <div className="glass-quiet rounded-xl">
          <button onClick={() => setShowContract((v) => !v)} className="flex w-full items-center gap-2 px-3.5 py-3 text-left text-[13px] font-medium">
            <ChevronRight size={14} className={`transition-transform ${showContract ? 'rotate-90' : ''}`} />
            Integration contract
            <span className="ml-auto text-xs font-normal text-dim">Shared by every agent</span>
          </button>
          {showContract && <pre className="max-h-80 overflow-auto border-t border-line px-3.5 py-3 font-mono text-[11.5px] leading-relaxed whitespace-pre-wrap text-haze">{contract}</pre>}
        </div>
      )}
      <ol className="space-y-2">
        {tasks.map((t) => (
          <li key={t.id} className={`rounded-xl border px-3.5 py-3 transition-colors ${t.status === 'active' ? 'border-arc/50 bg-arc/[0.06]' : 'border-line'}`}>
            <div className="flex items-start gap-3">
              <span className="mt-0.5">
                {t.status === 'done' ? <CheckCircle2 size={15} className="text-mint" />
                  : t.status === 'active' ? <Loader2 size={15} className="animate-spin text-arc" />
                    : t.kind === 'repair' ? <Wrench size={15} className="text-amber" />
                      : <span className="block h-[15px] w-[15px] rounded-full border border-dim" />}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-[13px] font-medium text-signal">{t.title}</p>
                <button onClick={() => onOpenFile(t.filepath)} className="mt-0.5 font-mono text-xs text-ion/80 hover:text-ion">{t.filepath}</button>
                {t.kind === 'repair' && <p className="mt-1 text-xs text-amber">Repair round {t.round}</p>}
                {t.summary && <p className="mt-1.5 line-clamp-3 text-xs text-haze">{t.summary}</p>}
              </div>
              <span className="shrink-0 text-right text-[11px] text-dim">
                {t.id}
                {t.lines ? <><br />{t.lines} lines</> : null}
                {t.duration_ms ? <><br />{formatMs(t.duration_ms)}</> : null}
              </span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

// ── Files ───────────────────────────────────────────────────────────────────
function Files({ project, open, onOpen, onToast, canReveal }: { project: ProjectDetail | null; open: string | null; onOpen: (p: string | null) => void; onToast: Props['onToast']; canReveal?: boolean }) {
  const [content, setContent] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const files = project?.files ?? [];
  const sizeKey = files.find((f) => f.path === open)?.size;

  useEffect(() => {
    if (!project || !open) return setContent(null);
    let stale = false;
    setLoading(true);
    setError(null);
    api.file(project.id, open)
      .then((r) => !stale && setContent(r.content))
      .catch((e) => !stale && setError(e.message))
      .finally(() => !stale && setLoading(false));
    return () => { stale = true; };
  }, [project?.id, open, sizeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!project) return <Empty>Generated files appear here as the Coder writes them.</Empty>;

  const reveal = async () => {
    try {
      await api.reveal(project.id);
      onToast('success', 'Opened the project folder.');
    } catch (e) {
      onToast('error', (e as Error).message);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap gap-2 border-b border-line px-4 py-3">
        <a href={api.downloadUrl(project.id)} className={`btn-primary flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs ${files.length ? '' : 'pointer-events-none opacity-40'}`}>
          <Download size={14} /> Download ZIP
        </a>
        {canReveal && <button onClick={reveal} className="btn-ghost flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs"><FolderOpen size={14} /> Open folder</button>}
      </div>
      {!files.length ? <Empty>No files yet.</Empty> : open ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center gap-2 border-b border-line px-4 py-2">
            <button onClick={() => onOpen(null)} className="text-xs text-haze hover:text-signal">All files</button>
            <ChevronRight size={12} className="text-dim" />
            <span className="truncate font-mono text-xs text-signal">{open}</span>
            {content && (
              <button onClick={() => { navigator.clipboard.writeText(content); onToast('success', `Copied ${open}.`); }}
                className="ml-auto text-dim hover:text-signal" aria-label="Copy file contents"><Copy size={13} /></button>
            )}
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            {loading && <p className="p-4 text-sm text-dim">Loading…</p>}
            {error && <p className="p-4 text-sm text-rose">{error}</p>}
            {content !== null && !loading && (open.toLowerCase().endsWith('.md')
              ? <div className="prose-chef px-5 py-3 text-sm"><ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown></div>
              : <CodeView code={content} />)}
          </div>
        </div>
      ) : (
        <ul className="px-2 py-2">
          {files.map((f) => (
            <li key={f.path}>
              <button onClick={() => onOpen(f.path)} className="flex w-full items-start gap-3 rounded-lg px-2.5 py-2 text-left hover:bg-white/[0.03]">
                <FileCode2 size={15} className="mt-0.5 shrink-0 text-ion/70" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="truncate font-mono text-[12.5px] text-signal">{f.path}</span>
                    <span className="shrink-0 text-[11px] text-dim">{formatBytes(f.size)}</span>
                  </div>
                  {f.summary && <p className="mt-0.5 line-clamp-2 text-xs text-haze">{f.summary}</p>}
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CodeView({ code }: { code: string }) {
  const lines = useMemo(() => code.split('\n'), [code]);
  return (
    <pre className="py-3 font-mono text-[12px] leading-[1.65]">
      {lines.map((l, i) => (
        <div key={i} className="flex hover:bg-white/[0.02]">
          <span className="w-12 shrink-0 pr-4 text-right text-dim/60 select-none">{i + 1}</span>
          <code className="pr-4 whitespace-pre text-signal/90">{l || ' '}</code>
        </div>
      ))}
    </pre>
  );
}

// ── Plan ────────────────────────────────────────────────────────────────────
function PlanView({ plan }: { plan: Plan | null }) {
  if (!plan) return <Empty>The Planner’s project plan appears here.</Empty>;
  return (
    <div className="space-y-5 px-5 py-5 text-sm">
      <div>
        <h3 className="text-lg font-semibold tracking-tight">{plan.name}</h3>
        <p className="mt-1 text-haze">{plan.description}</p>
        <p className="mt-2 text-xs text-dim">Stack: <span className="text-haze">{plan.techstack}</span></p>
      </div>
      {plan.change_summary && <Section title="This run"><p className="text-haze">{plan.change_summary}</p></Section>}
      <Section title="Features">
        <ul className="list-disc space-y-1 pl-5 text-haze marker:text-ion/60">{plan.features.map((f) => <li key={f}>{f}</li>)}</ul>
      </Section>
      <Section title={`Files (${plan.files.length})`}>
        <ul className="space-y-1.5">
          {plan.files.map((f) => (
            <li key={f.path} className="flex gap-3">
              <span className="w-40 shrink-0 truncate font-mono text-xs text-signal" title={f.path}>{f.path}</span>
              <span className="text-xs text-haze">{f.purpose}</span>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="How to run it"><pre className="rounded-lg bg-black/30 p-3 font-mono text-xs whitespace-pre-wrap text-signal/90">{plan.run_instructions}</pre></Section>
      {plan.assumptions.length > 0 && (
        <Section title="Assumptions">
          <ul className="list-disc space-y-1 pl-5 text-xs text-haze">{plan.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        </Section>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <div><h4 className="mb-2 text-[13px] font-medium text-signal">{title}</h4>{children}</div>;
}

// ── Checks ──────────────────────────────────────────────────────────────────
function Checks({ reports, onOpenFile }: { reports: Report[]; onOpenFile: (f: string) => void }) {
  if (!reports.length) return <Empty>Validation results appear here after the Validator reviews the code.</Empty>;
  return (
    <div className="space-y-4 px-4 py-4">
      {reports.map((r, idx) => (
        <div key={idx} className="glass-quiet rounded-xl px-4 py-3.5">
          <div className="flex items-center gap-2">
            {r.passed ? <CheckCircle2 size={16} className="text-mint" /> : <AlertTriangle size={16} className="text-amber" />}
            <p className="text-sm font-medium">
              {r.stage === 'static' ? 'Static checks' : 'Code review'}{r.round ? ` after repair round ${r.round}` : ''}
            </p>
            <span className={`ml-auto text-xs ${r.passed ? 'text-mint' : 'text-amber'}`}>{r.passed ? 'Passed' : 'Blocking issues'}</span>
          </div>
          {r.summary && <p className="mt-2 text-xs text-haze">{r.summary}</p>}
          {r.issues.length > 0 && <ul className="mt-3 space-y-2">{r.issues.map((i, n) => <IssueRow key={n} issue={i} onOpenFile={onOpenFile} />)}</ul>}
        </div>
      ))}
    </div>
  );
}

function IssueRow({ issue, onOpenFile }: { issue: Issue; onOpenFile: (f: string) => void }) {
  const err = issue.severity === 'error';
  return (
    <li className="rounded-lg border border-line px-3 py-2.5">
      <div className="flex items-center gap-2 text-xs">
        <span className={`rounded px-1.5 py-0.5 ${err ? 'bg-rose/15 text-rose' : 'bg-white/5 text-haze'}`}>{err ? 'Error' : 'Suggestion'}</span>
        <span className="text-dim">{issue.category}</span>
        <button onClick={() => onOpenFile(issue.filepath)} className="ml-auto truncate font-mono text-ion/80 hover:text-ion">{issue.filepath}</button>
      </div>
      <p className="mt-1.5 text-[13px] text-signal">{issue.description}</p>
      <p className="mt-1 text-xs text-haze">Fix: {issue.fix_instruction}</p>
    </li>
  );
}

// ── Runs ────────────────────────────────────────────────────────────────────
function Runs({ project }: { project: ProjectDetail | null }) {
  if (!project?.runs.length) return <Empty>Every request you make on this project is recorded here.</Empty>;
  return (
    <ol className="space-y-2 px-4 py-4">
      {[...project.runs].reverse().map((r) => {
        const s = STATUS_META[r.status];
        const tokens = Object.values(r.tokens).reduce((a, b) => a + b, 0);
        return (
          <li key={r.run_id} className="rounded-xl border border-line px-3.5 py-3">
            <div className="flex items-center gap-2 text-xs">
              <span className="h-1.5 w-1.5 rounded-full" style={{ background: s.color }} />
              <span style={{ color: s.color }}>{s.label}</span>
              <span className="text-dim">{r.mode === 'modify' ? 'Follow-up' : 'New build'}</span>
              <span className="ml-auto text-dim">{timeAgo(r.started_at)}</span>
            </div>
            <p className="mt-1.5 line-clamp-3 text-[13px] text-signal">{r.prompt}</p>
            <p className="mt-1.5 text-xs text-dim">
              {r.files_changed.length} file{r.files_changed.length === 1 ? '' : 's'} written
              {r.repair_rounds ? `, ${r.repair_rounds} repair round${r.repair_rounds === 1 ? '' : 's'}` : ''}
              {r.elapsed_s ? `, ${r.elapsed_s}s` : ''}
              {tokens ? `, ${tokens.toLocaleString()} tokens` : ''}
            </p>
            {r.error && <p className="mt-1 text-xs text-rose">{r.error.message}</p>}
          </li>
        );
      })}
    </ol>
  );
}
