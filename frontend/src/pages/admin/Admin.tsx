import { ArrowLeft, ChevronLeft, ChevronRight, Lock, Search, ShieldAlert, Users } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { SERIES, STATUS_HUES, SplitBar, StatTile, TimeChart, type Series } from '../../components/charts';
import { Button, Card, EmptyState, Notice, PageHeader, Pill, Segmented, errorMessage, fmtCompact, fmtDate, fmtDateTime, fmtInt } from '../../components/ui';
import { AGENT_BY_ID } from '../../lib/agents';
import { api } from '../../lib/api';
import { useAuth } from '../../lib/auth';
import { formatMs } from '../../lib/format';
import type {
  AdminUserDetail, AdminUserRow, AgentAnalytics, Granularity, Overview, PlatformSettings, Range, Registrations, UsageAnalytics,
} from '../../lib/types';

const RANGES: { value: Range; label: string }[] = [
  { value: '7d', label: '7 days' }, { value: '30d', label: '30 days' }, { value: '90d', label: '90 days' },
  { value: '12m', label: '12 months' }, { value: 'all', label: 'All time' },
];

/** Loads data for the current filters; keeps the previous result on screen while refetching. */
function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const run = useCallback(() => {
    setLoading(true);
    load().then((d) => { setData(d); setError(null); }).catch((e) => setError(errorMessage(e))).finally(() => setLoading(false));
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { run(); }, [run]);
  return { data, error, loading, reload: run };
}

function RangeBar({ range, onRange, grain, onGrain }: { range: Range; onRange: (r: Range) => void; grain?: Granularity | 'auto'; onGrain?: (g: Granularity | 'auto') => void }) {
  return (
    <div className="mb-5 flex flex-wrap items-center gap-3">
      <Segmented label="Date range" value={range} options={RANGES} onChange={onRange} />
      {grain && onGrain && (
        <Segmented label="Granularity" value={grain} onChange={onGrain}
          options={[{ value: 'auto', label: 'Auto' }, { value: 'day', label: 'Daily' }, { value: 'week', label: 'Weekly' }, { value: 'month', label: 'Monthly' }]} />
      )}
      <span className="text-xs text-dim">Times in UTC</span>
    </div>
  );
}

// ── Overview ─────────────────────────────────────────────────────────────────
export function AdminOverview() {
  const [range, setRange] = useState<Range>('30d');
  const ov = useLoad<Overview>(() => api.admin.overview(), []);
  const reg = useLoad<Registrations>(() => api.admin.registrations(range), [range]);
  const use = useLoad<UsageAnalytics>(() => api.admin.usage(range), [range]);
  const o = ov.data;

  return (
    <>
      <PageHeader title="Platform overview" subtitle="Live figures from the Chef database." />
      {ov.error && <div className="mb-4"><Notice tone="error">{ov.error}</Notice></div>}
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 md:grid-cols-4">
        <StatTile accent="#3be8ff" label="Total users" value={o ? fmtCompact(o.total_users) : '—'} sub={o && `${fmtInt(o.active_accounts)} active accounts · ${o.admins} admin${o.admins === 1 ? '' : 's'}`} />
        <StatTile label="New users" value={o ? fmtInt(o.new_today) : '—'} sub={o && `today · ${fmtInt(o.new_7d)} this week · ${fmtInt(o.new_30d)} in 30 days`} />
        <StatTile label="Active users" value={o ? fmtInt(o.active_users_7d) : '—'} sub={o && `signed in within 7 days · ${fmtInt(o.active_users_30d)} in 30 days`} />
        <StatTile label="Projects" value={o ? fmtCompact(o.total_projects) : '—'} sub={o && `${fmtInt(o.total_runs)} run${o.total_runs === 1 ? '' : 's'} · ${o.runs_in_progress} running now`} />
        <StatTile label="Agent executions" value={o ? fmtCompact(o.total_agent_executions) : '—'} sub="Planner, Architect, Coder, Validator steps" />
        <StatTile label="Tokens processed" value={o ? fmtCompact(o.input_tokens + o.output_tokens) : '—'} sub={o && `${fmtCompact(o.input_tokens)} in · ${fmtCompact(o.output_tokens)} out`} />
        <StatTile label="Users with own key" value={o ? fmtInt(o.users_with_api_key) : '—'} sub="saved and encrypted" />
        <StatTile label="Avg. run time" value={use.data?.avg_run_duration_s != null ? `${use.data.avg_run_duration_s}s` : '—'} sub="completed runs in range" />
      </div>

      <div className="mt-8"><RangeBar range={range} onRange={setRange} /></div>
      <div className="grid gap-5 xl:grid-cols-2">
        <Card>
          {reg.data ? (
            <TimeChart title="New registrations" kind="line" grain={reg.data.granularity} fade={reg.loading}
              data={reg.data.series} series={[{ key: 'value', label: 'Registrations', color: SERIES[0] }]}
              footer={<p className="text-xs text-haze">{fmtInt(reg.data.total)} in range{reg.data.growth?.pct != null ? ` · ${reg.data.growth.pct > 0 ? '+' : ''}${reg.data.growth.pct}% vs previous period` : ''}</p>} />
          ) : <ChartPlaceholder error={reg.error} />}
        </Card>
        <Card>
          {use.data ? <RunsChart data={use.data} fade={use.loading} /> : <ChartPlaceholder error={use.error} />}
        </Card>
      </div>
    </>
  );
}

function ChartPlaceholder({ error }: { error: string | null }) {
  return error ? <Notice tone="error">{error}</Notice> : <div className="h-[280px] animate-pulse rounded-xl bg-white/[0.02]" />;
}

const RUN_SERIES: Series[] = [
  { key: 'completed', label: 'Validated', color: STATUS_HUES.good },
  { key: 'completed_with_issues', label: 'With issues', color: STATUS_HUES.warning },
  { key: 'failed', label: 'Failed', color: STATUS_HUES.critical },
  { key: 'cancelled', label: 'Stopped', color: STATUS_HUES.neutral },
];

function RunsChart({ data, fade }: { data: UsageAnalytics; fade?: boolean }) {
  const t = data.run_totals;
  const finished = t.completed + t.completed_with_issues + t.failed + t.cancelled;
  return (
    <TimeChart title="Agent runs by outcome" kind="stacked" grain={data.granularity} fade={fade} data={data.runs} series={RUN_SERIES}
      footer={<p className="text-xs text-haze">{fmtInt(finished)} finished · success rate {finished ? Math.round(((t.completed + t.completed_with_issues) / finished) * 100) : 0}%</p>} />
  );
}

// ── Registrations ────────────────────────────────────────────────────────────
export function AdminRegistrations() {
  const [range, setRange] = useState<Range>('30d');
  const [grain, setGrain] = useState<Granularity | 'auto'>('auto');
  const reg = useLoad<Registrations>(() => api.admin.registrations(range, grain === 'auto' ? undefined : grain), [range, grain]);
  const d = reg.data;
  return (
    <>
      <PageHeader title="User analytics" subtitle="Registrations over time, from account creation dates." />
      <RangeBar range={range} onRange={setRange} grain={grain} onGrain={setGrain} />
      {reg.error && <div className="mb-4"><Notice tone="error">{reg.error}</Notice></div>}
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 md:grid-cols-4">
        <StatTile label="Registrations in range" value={d ? fmtInt(d.total) : '—'} />
        <StatTile label="Total at end of range" value={d ? fmtInt(d.series.at(-1)?.cumulative ?? d.baseline) : '—'} />
        <StatTile label="Previous period" value={d?.growth ? fmtInt(d.growth.previous) : '—'} sub={range === 'all' ? 'Not applicable to all time' : 'same length, just before'} />
        <StatTile label="Growth" value={d?.growth?.pct != null ? `${d.growth.pct > 0 ? '+' : ''}${d.growth.pct}%` : '—'}
          sub={d?.growth && d.growth.pct == null ? 'No registrations in the previous period' : undefined} />
      </div>
      <div className="mt-5 grid gap-5">
        <Card>
          {d ? <TimeChart title={`${d.granularity === 'day' ? 'Daily' : d.granularity === 'week' ? 'Weekly' : 'Monthly'} registrations`} kind="stacked"
            grain={d.granularity} fade={reg.loading} data={d.series} series={[{ key: 'value', label: 'Registrations', color: SERIES[0] }]} /> : <ChartPlaceholder error={null} />}
        </Card>
        <Card>
          {d ? <TimeChart title="Cumulative users" kind="line" grain={d.granularity} fade={reg.loading} data={d.series}
            series={[{ key: 'cumulative', label: 'Users', color: SERIES[0] }]} /> : <ChartPlaceholder error={null} />}
        </Card>
      </div>
    </>
  );
}

// ── Usage ────────────────────────────────────────────────────────────────────
export function AdminUsage() {
  const [range, setRange] = useState<Range>('30d');
  const use = useLoad<UsageAnalytics>(() => api.admin.usage(range), [range]);
  const d = use.data;
  const src = d?.by_source;
  const tokens = (s?: { input_tokens: number; output_tokens: number }) => (s ? s.input_tokens + s.output_tokens : 0);
  const money = (n: number | null | undefined) => (n == null ? '—' : `$${n.toFixed(2)}`);
  return (
    <>
      <PageHeader title="Platform usage" subtitle="Projects, runs and OpenAI token consumption, split by whose key paid for it." />
      <RangeBar range={range} onRange={setRange} />
      {use.error && <div className="mb-4"><Notice tone="error">{use.error}</Notice></div>}
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 md:grid-cols-4">
        <StatTile label="Projects created" value={d ? fmtInt(d.projects.reduce((a, p) => a + p.value, 0)) : '—'} />
        <StatTile label="Runs" value={d ? fmtInt(Object.values(d.run_totals).reduce((a, b) => a + b, 0)) : '—'} sub={d && `${fmtInt(d.run_totals.failed)} failed`} />
        <StatTile label="Tokens" value={d ? fmtCompact(tokens(src?.platform) + tokens(src?.user)) : '—'} />
        <StatTile label="Estimated spend" value={d?.pricing_configured ? money(d.estimated_cost) : 'Not configured'}
          sub={d && (d.pricing_configured ? 'from CHEF_MODEL_PRICING' : 'Set CHEF_MODEL_PRICING to estimate costs')} />
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-[1.6fr_1fr]">
        <Card>
          {d ? <TimeChart title="Tokens by key source" kind="stacked" grain={d.granularity} fade={use.loading} data={d.tokens}
            series={[{ key: 'platform', label: 'Platform key (admins)', color: SERIES[0] }, { key: 'user', label: 'User keys', color: SERIES[1] }]} /> : <ChartPlaceholder error={null} />}
        </Card>
        <Card title="Consumption split" subtitle="Platform-key usage is billed to the operator; user-key usage to each user.">
          {src ? (
            <>
              <SplitBar format={fmtCompact} parts={[
                { label: 'Platform key', value: tokens(src.platform), color: SERIES[0] },
                { label: 'User keys', value: tokens(src.user), color: SERIES[1] },
              ]} />
              {d?.pricing_configured && (
                <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-line pt-4 text-sm">
                  <div><dt className="text-xs text-haze">Platform est.</dt><dd className="font-medium text-signal">{money(src.platform.estimated_cost)}</dd></div>
                  <div><dt className="text-xs text-haze">User keys est.</dt><dd className="font-medium text-signal">{money(src.user.estimated_cost)}</dd></div>
                </dl>
              )}
            </>
          ) : <ChartPlaceholder error={null} />}
        </Card>
        <Card>
          {d ? <TimeChart title="Projects created" kind="stacked" grain={d.granularity} fade={use.loading} data={d.projects}
            series={[{ key: 'value', label: 'Projects', color: SERIES[0] }]} /> : <ChartPlaceholder error={null} />}
        </Card>
        <Card>{d ? <RunsChart data={d} fade={use.loading} /> : <ChartPlaceholder error={null} />}</Card>
      </div>
    </>
  );
}

// ── Agent executions ─────────────────────────────────────────────────────────
export function AdminAgents() {
  const [range, setRange] = useState<Range>('30d');
  const ag = useLoad<AgentAnalytics>(() => api.admin.agents(range), [range]);
  const d = ag.data;
  const maxExec = Math.max(1, ...(d?.agents.map((a) => a.executions) ?? [1]));
  return (
    <>
      <PageHeader title="Agent executions" subtitle="Every planner, architect, coder and validator step recorded from real runs." />
      <RangeBar range={range} onRange={setRange} />
      {ag.error && <div className="mb-4"><Notice tone="error">{ag.error}</Notice></div>}
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 md:grid-cols-4">
        <StatTile label="Finished runs" value={d ? fmtInt(d.finished_runs) : '—'} />
        <StatTile label="Passed validation" value={d ? fmtInt(d.validation_passed_runs) : '—'}
          sub={d && d.finished_runs ? `${Math.round((d.validation_passed_runs / d.finished_runs) * 100)}% of finished runs` : undefined} />
        <StatTile label="Avg. repair rounds" value={d?.avg_repair_rounds != null ? String(d.avg_repair_rounds) : '—'} />
        <StatTile label="Executions" value={d ? fmtInt(d.agents.reduce((a, x) => a + x.executions, 0)) : '—'} />
      </div>
      <Card className={`mt-5 transition-opacity ${ag.loading && d ? 'opacity-50' : ''}`} title="By agent">
        <ul className="space-y-3 md:hidden">
          {d?.agents.map((a) => {
            const meta = AGENT_BY_ID[a.agent];
            const cell = (label: string, value: string) => (
              <div className="flex justify-between gap-2"><dt className="text-dim">{label}</dt><dd className="tabular-nums text-signal">{value}</dd></div>
            );
            return (
              <li key={a.agent} className="rounded-xl border border-line p-3.5">
                <div className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-sm font-medium"><span className="h-2 w-2 rounded-full" style={{ background: meta.color }} aria-hidden />{meta.name}</span>
                  <span className="text-sm tabular-nums text-signal">{fmtInt(a.executions)} <span className="text-xs text-dim">runs</span></span>
                </div>
                <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/[0.05]"><div className="h-full rounded-full" style={{ width: `${(a.executions / maxExec) * 100}%`, background: SERIES[0] }} /></div>
                <dl className="mt-3 grid grid-cols-1 gap-x-5 gap-y-1 text-xs min-[360px]:grid-cols-2">
                  {cell('Succeeded', fmtInt(a.succeeded))}
                  {cell('Failed', fmtInt(a.failed))}
                  {cell('Stopped', fmtInt(a.cancelled))}
                  {cell('Tokens', fmtCompact(a.tokens))}
                  {cell('Avg time', a.avg_duration_ms != null ? formatMs(a.avg_duration_ms) : '—')}
                  {cell('p95 time', a.p95_duration_ms != null ? formatMs(a.p95_duration_ms) : '—')}
                </dl>
              </li>
            );
          })}
        </ul>
        <div className="hidden overflow-x-auto md:block">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="text-left text-xs text-haze">
              <tr className="border-b border-line">
                <th className="py-2 pr-4 font-medium">Agent</th><th className="py-2 pr-4 font-medium">Executions</th>
                <th className="py-2 pr-4 text-right font-medium">Succeeded</th><th className="py-2 pr-4 text-right font-medium">Failed</th>
                <th className="py-2 pr-4 text-right font-medium">Stopped</th><th className="py-2 pr-4 text-right font-medium">Avg time</th>
                <th className="py-2 pr-4 text-right font-medium">p95 time</th><th className="py-2 text-right font-medium">Tokens</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {d?.agents.map((a) => {
                const meta = AGENT_BY_ID[a.agent];
                return (
                  <tr key={a.agent} className="border-b border-line last:border-0">
                    <td className="py-3 pr-4"><span className="flex items-center gap-2"><span className="h-2 w-2 rounded-full" style={{ background: meta.color }} aria-hidden />{meta.name}</span></td>
                    <td className="py-3 pr-4">
                      <div className="flex items-center gap-3">
                        <div className="h-1.5 w-28 overflow-hidden rounded-full bg-white/[0.05]"><div className="h-full rounded-full" style={{ width: `${(a.executions / maxExec) * 100}%`, background: SERIES[0] }} /></div>
                        <span className="text-signal">{fmtInt(a.executions)}</span>
                      </div>
                    </td>
                    <td className="py-3 pr-4 text-right text-signal">{fmtInt(a.succeeded)}</td>
                    <td className="py-3 pr-4 text-right text-signal">{fmtInt(a.failed)}</td>
                    <td className="py-3 pr-4 text-right text-signal">{fmtInt(a.cancelled)}</td>
                    <td className="py-3 pr-4 text-right text-signal">{a.avg_duration_ms != null ? formatMs(a.avg_duration_ms) : '—'}</td>
                    <td className="py-3 pr-4 text-right text-signal">{a.p95_duration_ms != null ? formatMs(a.p95_duration_ms) : '—'}</td>
                    <td className="py-3 text-right text-signal">{fmtCompact(a.tokens)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      <Card className="mt-5" title="Why runs failed" subtitle="Error codes recorded on failed runs.">
        {d && d.failure_reasons.length ? (
          <ul className="space-y-2 text-sm">
            {d.failure_reasons.map((f) => (
              <li key={f.code} className="flex items-center justify-between border-b border-line pb-2 last:border-0">
                <code className="font-mono text-xs text-signal">{f.code}</code><span className="tabular-nums text-signal">{fmtInt(f.count)}</span>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-haze">No failed runs in this range.</p>}
      </Card>
    </>
  );
}

// ── Users ────────────────────────────────────────────────────────────────────
export function AdminUsers() {
  const navigate = useNavigate();
  const [q, setQ] = useState('');
  const [filters, setFilters] = useState({ role: '', status: '', key: '', sort: 'newest' });
  const [page, setPage] = useState(1);
  const [debounced, setDebounced] = useState('');
  useEffect(() => { const t = window.setTimeout(() => { setDebounced(q); setPage(1); }, 250); return () => window.clearTimeout(t); }, [q]);
  const list = useLoad(() => api.admin.users({ q: debounced, ...filters, page, page_size: 25 }), [debounced, filters, page]);
  const d = list.data;
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;
  const select = (k: keyof typeof filters, label: string, opts: [string, string][]) => (
    <select aria-label={label} value={filters[k]} onChange={(e) => { setFilters({ ...filters, [k]: e.target.value }); setPage(1); }}
      className="w-full min-w-0 rounded-xl border border-line bg-void/60 px-3 py-2.5 text-sm text-signal focus:border-ion/50 focus:outline-none sm:w-auto">
      {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );

  return (
    <>
      <PageHeader title="User management" subtitle={d ? `${fmtInt(d.total)} account${d.total === 1 ? '' : 's'} match` : 'Search and manage accounts.'} />
      <div className="mb-5 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap">
        <div className="relative col-span-2 sm:min-w-[220px] sm:flex-1">
          <Search size={16} className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-dim" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or email" aria-label="Search users" inputMode="search" enterKeyHint="search" autoCapitalize="none" autoCorrect="off" spellCheck={false}
            className="w-full rounded-xl border border-line bg-void/60 py-2.5 pr-3 pl-10 text-sm text-signal placeholder:text-dim focus:border-ion/50 focus:outline-none" />
        </div>
        {select('role', 'Role', [['', 'All roles'], ['user', 'Members'], ['admin', 'Admins']])}
        {select('status', 'Status', [['', 'Any status'], ['active', 'Active'], ['inactive', 'Deactivated']])}
        {select('key', 'API key', [['', 'Any key status'], ['set', 'Has own key'], ['missing', 'No key']])}
        {select('sort', 'Sort', [['newest', 'Newest first'], ['oldest', 'Oldest first'], ['last_login', 'Recent sign-in'], ['name', 'Name']])}
      </div>
      {list.error && <div className="mb-4"><Notice tone="error">{list.error}</Notice></div>}
      <Card className={`!p-0 transition-opacity ${list.loading && d ? 'opacity-50' : ''}`}>
        {d && d.users.length === 0 ? <div className="p-6"><EmptyState icon={<Users size={22} />} title="No users match these filters" /></div> : (
          <>
          <ul className="divide-y divide-line md:hidden">
            {d?.users.map((u: AdminUserRow) => (
              <li key={u.id}>
                <Link to={`/admin/users/${u.id}`} className="block px-4 py-3.5 hover:bg-white/[0.02]">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-signal">{u.full_name}</p>
                      <p className="truncate text-xs text-dim">{u.email}</p>
                    </div>
                    <ChevronRight size={16} className="mt-1 shrink-0 text-dim" aria-hidden />
                  </div>
                  <div className="mt-2.5 flex flex-wrap items-center gap-2 text-xs">
                    {u.role === 'admin' ? <Pill color="#9b6bff">Admin</Pill> : <span className="text-haze">Member</span>}
                    {u.is_active ? <Pill color={STATUS_HUES.good}>Active</Pill> : <Pill color={STATUS_HUES.critical}>Deactivated</Pill>}
                    <span className="text-haze">Key: {u.role === 'admin' ? 'Platform' : u.has_api_key ? 'Saved' : 'None'}</span>
                  </div>
                  <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                    <div className="flex justify-between gap-2"><dt className="text-dim">Projects</dt><dd className="tabular-nums text-signal">{fmtInt(u.projects)}</dd></div>
                    <div className="flex justify-between gap-2"><dt className="text-dim">Runs</dt><dd className="tabular-nums text-signal">{fmtInt(u.runs)}</dd></div>
                    <div className="col-span-2 flex justify-between gap-2"><dt className="text-dim">Joined</dt><dd className="text-haze">{fmtDate(u.created_at)}</dd></div>
                    <div className="col-span-2 flex justify-between gap-2"><dt className="text-dim">Last sign-in</dt><dd className="text-haze">{fmtDateTime(u.last_login_at)}</dd></div>
                  </dl>
                </Link>
              </li>
            ))}
          </ul>
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full min-w-[820px] text-sm">
              <thead className="text-left text-xs text-haze">
                <tr className="border-b border-line">
                  <th className="px-5 py-3 font-medium">User</th><th className="px-3 py-3 font-medium">Role</th><th className="px-3 py-3 font-medium">Status</th>
                  <th className="px-3 py-3 font-medium">Key</th><th className="px-3 py-3 text-right font-medium">Projects</th>
                  <th className="px-3 py-3 text-right font-medium">Runs</th><th className="px-3 py-3 font-medium">Joined</th><th className="px-5 py-3 font-medium">Last sign-in</th>
                </tr>
              </thead>
              <tbody>
                {d?.users.map((u: AdminUserRow) => (
                  <tr key={u.id} onClick={() => navigate(`/admin/users/${u.id}`)} className="cursor-pointer border-b border-line last:border-0 hover:bg-white/[0.02]">
                    <td className="px-5 py-3">
                      <Link to={`/admin/users/${u.id}`} onClick={(e) => e.stopPropagation()} className="block font-medium text-signal hover:text-ion">{u.full_name}</Link>
                      <span className="text-xs text-dim">{u.email}</span>
                    </td>
                    <td className="px-3 py-3">{u.role === 'admin' ? <Pill color="#9b6bff">Admin</Pill> : <span className="text-haze">Member</span>}</td>
                    <td className="px-3 py-3">{u.is_active ? <Pill color={STATUS_HUES.good}>Active</Pill> : <Pill color={STATUS_HUES.critical}>Deactivated</Pill>}</td>
                    <td className="px-3 py-3 text-haze">{u.role === 'admin' ? 'Platform' : u.has_api_key ? 'Saved' : 'None'}</td>
                    <td className="px-3 py-3 text-right tabular-nums text-signal">{fmtInt(u.projects)}</td>
                    <td className="px-3 py-3 text-right tabular-nums text-signal">{fmtInt(u.runs)}</td>
                    <td className="px-3 py-3 text-haze">{fmtDate(u.created_at)}</td>
                    <td className="px-5 py-3 text-haze">{fmtDateTime(u.last_login_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
      </Card>
      {d && pages > 1 && (
        <div className="mt-4 flex items-center justify-end gap-3 text-sm text-haze">
          <span>Page {page} of {pages}</span>
          <Button variant="ghost" className="!px-2.5" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft size={16} /></Button>
          <Button variant="ghost" className="!px-2.5" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight size={16} /></Button>
        </div>
      )}
    </>
  );
}

export function AdminUserDetailPage() {
  const { id = '' } = useParams();
  const { user: me } = useAuth();
  const det = useLoad<AdminUserDetail>(() => api.admin.user(id), [id]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: 'success' | 'error'; text: string } | null>(null);
  const [confirmRole, setConfirmRole] = useState<null | 'admin' | 'user'>(null);
  const [confirmEmail, setConfirmEmail] = useState('');
  const d = det.data;
  const self = d?.user.id === me?.id;

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg(null);
    try { await fn(); setMsg({ tone: 'success', text: ok }); det.reload(); } catch (e) { setMsg({ tone: 'error', text: errorMessage(e) }); } finally { setBusy(false); }
  };

  if (det.error) return <Notice tone="error">{det.error}</Notice>;
  if (!d) return <p className="text-sm text-dim">Loading…</p>;
  const u = d.user;
  const runsTotal = Object.values(d.runs).reduce((a, b) => a + (b ?? 0), 0);

  return (
    <>
      <Link to="/admin/users" className="mb-4 inline-flex items-center gap-1.5 text-sm text-haze hover:text-signal"><ArrowLeft size={15} /> All users</Link>
      <PageHeader title={u.full_name} subtitle={u.email}
        action={<div className="flex gap-2">{u.role === 'admin' ? <Pill color="#9b6bff">Admin</Pill> : <Pill color="#8fa0c2">Member</Pill>}
          {u.is_active ? <Pill color={STATUS_HUES.good}>Active</Pill> : <Pill color={STATUS_HUES.critical}>Deactivated</Pill>}</div>} />
      {msg && <div className="mb-4"><Notice tone={msg.tone}>{msg.text}</Notice></div>}
      <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 md:grid-cols-4">
        <StatTile label="Projects" value={fmtInt(d.project_count)} />
        <StatTile label="Runs" value={fmtInt(runsTotal)} sub={`${fmtInt(d.runs.failed ?? 0)} failed`} />
        <StatTile label="Tokens" value={fmtCompact(d.input_tokens + d.output_tokens)} />
        <StatTile label="Active sessions" value={fmtInt(d.active_sessions)} />
      </div>
      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card title="Account">
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 text-sm">
            <dt className="text-haze">Joined</dt><dd className="text-signal">{fmtDateTime(u.created_at)}</dd>
            <dt className="text-haze">Last sign-in</dt><dd className="text-signal">{fmtDateTime(u.last_login_at)}</dd>
            <dt className="text-haze">Email verified</dt><dd className="text-signal">{u.email_verified ? 'Yes' : 'No'}</dd>
            <dt className="text-haze">OpenAI key</dt><dd className="text-signal">{u.role === 'admin' ? 'Uses platform key' : d.api_key.configured ? `Saved (${d.api_key.status})` : 'Not saved'}</dd>
            <dt className="text-haze">Sign-in lock</dt><dd className="text-signal">{d.locked ? 'Locked after failed attempts' : 'Not locked'}</dd>
          </dl>
        </Card>
        <Card title="Manage" subtitle={self ? 'You can’t change your own status or role.' : 'Changes take effect immediately and are recorded in the activity log.'}>
          <div className="flex flex-wrap gap-2">
            <Button variant={u.is_active ? 'danger' : 'primary'} busy={busy} disabled={self}
              onClick={() => { if (window.confirm(u.is_active ? `Deactivate ${u.email}? They’ll be signed out immediately.` : `Reactivate ${u.email}?`)) act(() => api.admin.setStatus(u.id, !u.is_active), u.is_active ? 'Account deactivated.' : 'Account reactivated.'); }}>
              {u.is_active ? 'Deactivate account' : 'Reactivate account'}
            </Button>
            <Button variant="ghost" disabled={self || busy} onClick={() => { setConfirmRole(u.role === 'admin' ? 'user' : 'admin'); setConfirmEmail(''); }}>
              {u.role === 'admin' ? 'Remove admin role' : 'Make admin'}
            </Button>
            {d.locked && <Button variant="ghost" disabled={busy} onClick={() => act(() => api.admin.unlock(u.id), 'Sign-in lock cleared.')}><Lock size={14} /> Unlock</Button>}
          </div>
          {confirmRole && (
            <div className="mt-4 space-y-3 rounded-xl border border-amber/30 bg-amber/[0.06] p-4">
              <p className="flex items-start gap-2 text-sm text-signal"><ShieldAlert size={16} className="mt-0.5 shrink-0 text-amber" />
                {confirmRole === 'admin'
                  ? 'Admins can see platform analytics, manage every account, and their runs use the platform OpenAI key (billed to the operator).'
                  : 'This user will lose admin access and will need their own OpenAI key to run Chef.'}
              </p>
              <label className="block text-xs text-haze">Type <span className="font-mono text-signal">{u.email}</span> to confirm
                <input value={confirmEmail} onChange={(e) => setConfirmEmail(e.target.value)} autoComplete="off" inputMode="email" autoCapitalize="none" autoCorrect="off" spellCheck={false} enterKeyHint="done"
                  className="mt-1.5 w-full rounded-xl border border-line bg-void/60 px-3 py-2 text-sm text-signal focus:border-ion/50 focus:outline-none" />
              </label>
              <div className="flex gap-2">
                <Button busy={busy} disabled={confirmEmail.trim().toLowerCase() !== u.email}
                  onClick={() => act(() => api.admin.setRole(u.id, confirmRole, confirmEmail), 'Role updated. The user was signed out.').then(() => setConfirmRole(null))}>Confirm role change</Button>
                <Button variant="ghost" onClick={() => setConfirmRole(null)}>Cancel</Button>
              </div>
            </div>
          )}
        </Card>
        <Card title="Recent projects" subtitle="Names only. Admins don’t browse users’ code or prompts.">
          {d.recent_projects.length ? (
            <ul className="space-y-2 text-sm">{d.recent_projects.map((p) => (
              <li key={p.id} className="flex justify-between gap-3 border-b border-line pb-2 last:border-0"><span className="truncate text-signal">{p.name}</span><span className="shrink-0 text-xs text-dim">{fmtDate(p.updated_at)}</span></li>
            ))}</ul>
          ) : <p className="text-sm text-haze">No projects yet.</p>}
        </Card>
        <Card title="Recent activity">
          <EventList events={d.recent_events} />
        </Card>
      </div>
    </>
  );
}

// ── Activity ─────────────────────────────────────────────────────────────────
const EVENT_LABELS: Record<string, string> = {
  'user.registered': 'Registered', 'user.email_verified': 'Verified email', 'user.deleted_self': 'Deleted account',
  'auth.login': 'Signed in', 'auth.logout': 'Signed out', 'auth.login_failed': 'Failed sign-in', 'auth.login_blocked': 'Sign-in blocked (locked)',
  'auth.account_locked': 'Account locked', 'auth.login_disabled_account': 'Sign-in to disabled account', 'auth.password_changed': 'Changed password',
  'auth.password_change_failed': 'Failed password change', 'auth.password_reset': 'Password reset (CLI)', 'credential.saved': 'Saved API key', 'credential.removed': 'Removed API key',
  'credential.validated': 'Re-checked API key', 'admin.user_activated': 'Account reactivated', 'admin.user_deactivated': 'Account deactivated',
  'admin.role_changed': 'Role changed', 'admin.user_unlocked': 'Sign-in lock cleared', 'admin.settings_changed': 'Platform settings changed',
  'admin.created': 'Admin provisioned', 'run.failed': 'Run failed',
};
const SEVERITY_COLOR = { info: '#8fa0c2', warning: STATUS_HUES.warning, critical: STATUS_HUES.critical };

function EventList({ events }: { events: { id: string; type: string; severity: 'info' | 'warning' | 'critical'; created_at: string; actor: string | null; target: string | null; ip: string | null; details: Record<string, unknown> }[] }) {
  if (!events.length) return <p className="text-sm text-haze">No events.</p>;
  return (
    <ul className="divide-y divide-line">
      {events.map((e) => {
        const detail = Object.entries(e.details).filter(([, v]) => v !== null && v !== undefined && typeof v !== 'object').map(([k, v]) => `${k.replace(/_/g, ' ')}: ${String(v)}`).join(' · ');
        return (
          <li key={e.id} className="flex gap-3 py-2.5 text-sm">
            <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full" style={{ background: SEVERITY_COLOR[e.severity] }} aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="text-signal">{EVENT_LABELS[e.type] ?? e.type}{e.severity !== 'info' && <span className="ml-2 text-xs text-haze">({e.severity})</span>}</p>
              <p className="truncate text-xs text-dim">
                {[e.actor && `by ${e.actor}`, e.target && e.target !== e.actor && `for ${e.target}`, e.ip && `from ${e.ip}`, detail].filter(Boolean).join(' · ') || '—'}
              </p>
            </div>
            <time className="shrink-0 text-xs text-dim" dateTime={e.created_at}>{fmtDateTime(e.created_at)}</time>
          </li>
        );
      })}
    </ul>
  );
}

export function AdminActivity() {
  const [range, setRange] = useState<Range>('30d');
  const [category, setCategory] = useState('');
  const [severity, setSeverity] = useState('');
  const [page, setPage] = useState(1);
  const act = useLoad(() => api.admin.activity({ range, category: category || undefined, severity: severity || undefined, page }), [range, category, severity, page]);
  const d = act.data;
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;
  return (
    <>
      <PageHeader title="Activity" subtitle="Security and account events. Passwords, keys, tokens and prompts are never recorded." />
      <RangeBar range={range} onRange={(r) => { setRange(r); setPage(1); }} />
      <div className="mb-5 flex flex-wrap gap-3">
        <Segmented label="Category" value={category} onChange={(v) => { setCategory(v); setPage(1); }}
          options={[{ value: '', label: 'All' }, { value: 'registrations', label: 'Registrations' }, { value: 'logins', label: 'Sign-ins' }, { value: 'security', label: 'Security' }, { value: 'admin', label: 'Admin' }, { value: 'runs', label: 'Runs' }]} />
        <Segmented label="Severity" value={severity} onChange={(v) => { setSeverity(v); setPage(1); }}
          options={[{ value: '', label: 'Any' }, { value: 'warning', label: 'Warnings' }, { value: 'critical', label: 'Critical' }]} />
      </div>
      {act.error && <div className="mb-4"><Notice tone="error">{act.error}</Notice></div>}
      <div className={`grid gap-5 xl:grid-cols-[1.4fr_1fr] transition-opacity ${act.loading && d ? 'opacity-50' : ''}`}>
        <Card title="Events" subtitle={d ? `${fmtInt(d.total)} in range` : undefined}>
          {d ? <EventList events={d.events} /> : <p className="text-sm text-dim">Loading…</p>}
          {d && pages > 1 && (
            <div className="mt-4 flex items-center justify-end gap-3 text-sm text-haze">
              <span>Page {page} of {pages}</span>
              <Button variant="ghost" className="!px-2.5" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft size={16} /></Button>
              <Button variant="ghost" className="!px-2.5" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight size={16} /></Button>
            </div>
          )}
        </Card>
        {(category === '' || category === 'runs') && (
          <Card title="Recent runs">
            {d?.recent_runs.length ? (
              <ul className="divide-y divide-line text-sm">
                {d.recent_runs.map((r) => (
                  <li key={r.id} className="flex items-center gap-3 py-2.5">
                    <span className="h-2 w-2 shrink-0 rounded-full" aria-hidden style={{ background: r.status === 'completed' ? STATUS_HUES.good : r.status === 'completed_with_issues' ? STATUS_HUES.warning : r.status === 'failed' ? STATUS_HUES.critical : STATUS_HUES.neutral }} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-signal">{r.user}</p>
                      <p className="text-xs text-dim">{r.status.replace(/_/g, ' ')}{r.error_code ? ` · ${r.error_code}` : ''} · {r.credential_source} key{r.duration_s != null ? ` · ${r.duration_s}s` : ''}</p>
                    </div>
                    <time className="shrink-0 text-xs text-dim">{fmtDateTime(r.started_at)}</time>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-haze">No runs in this range.</p>}
          </Card>
        )}
      </div>
    </>
  );
}

// ── Settings ─────────────────────────────────────────────────────────────────
export function AdminSettings() {
  const st = useLoad<PlatformSettings>(() => api.admin.settings(), []);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const s = st.data;
  const toggle = async () => {
    if (!s) return;
    if (!window.confirm(s.registration_open ? 'Close public registration? Existing users can still sign in.' : 'Open public registration?')) return;
    setBusy(true); setErr(null);
    try { await api.admin.updateSettings({ registration_open: !s.registration_open }); st.reload(); } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const yes = (b: boolean, good = 'Configured', bad = 'Not configured') => <Pill color={b ? STATUS_HUES.good : STATUS_HUES.warning}>{b ? good : bad}</Pill>;
  return (
    <>
      <PageHeader title="Admin settings" subtitle="Runtime configuration. Secrets are set through server environment variables and are never shown here." />
      {(st.error || err) && <div className="mb-4"><Notice tone="error">{st.error || err}</Notice></div>}
      {s && (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card title="Registration" subtitle="Controls whether new people can create accounts.">
            <div className="flex items-center justify-between gap-4">
              <span className="text-sm text-signal">Public sign-up is {s.registration_open ? 'open' : 'closed'}</span>
              <Button variant={s.registration_open ? 'danger' : 'primary'} busy={busy} onClick={toggle}>{s.registration_open ? 'Close registration' : 'Open registration'}</Button>
            </div>
          </Card>
          <Card title="Models">
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2.5 text-sm">
              <dt className="text-haze">Agents</dt><dd className="font-mono text-signal">{s.model}</dd>
              <dt className="text-haze">Speech-to-text</dt><dd className="font-mono text-signal">{s.stt_model}</dd>
              <dt className="text-haze">Text-to-speech</dt><dd className="font-mono text-signal">{s.tts_model}</dd>
            </dl>
          </Card>
          <Card title="Security & services">
            <dl className="grid grid-cols-[1fr_auto] items-center gap-y-3 text-sm">
              <dt className="text-haze">Environment</dt><dd className="font-mono text-signal">{s.environment}</dd>
              <dt className="text-haze">Platform OpenAI key</dt><dd>{yes(s.platform_key_configured)}</dd>
              <dt className="text-haze">API-key encryption</dt><dd>{yes(s.encryption_configured)}</dd>
              <dt className="text-haze">Email (SMTP)</dt><dd>{yes(s.email_configured)}</dd>
              <dt className="text-haze">Email verification</dt><dd>{yes(s.email_verification_required, 'Required', 'Optional')}</dd>
              <dt className="text-haze">Cost estimation</dt><dd>{yes(s.pricing_configured)}</dd>
            </dl>
          </Card>
          <Card title="Limits">
            <dl className="grid grid-cols-[1fr_auto] gap-y-2.5 text-sm tabular-nums">
              <dt className="text-haze">Concurrent runs (server)</dt><dd className="text-signal">{s.max_concurrent_runs}</dd>
              <dt className="text-haze">Concurrent runs per user</dt><dd className="text-signal">{s.max_runs_per_user}</dd>
              <dt className="text-haze">Session idle timeout</dt><dd className="text-signal">{Math.round(s.session_idle_minutes / 60)} h</dd>
              <dt className="text-haze">Session lifetime</dt><dd className="text-signal">{s.session_max_days} days</dd>
              <dt className="text-haze">Lockout</dt><dd className="text-signal">{s.login_max_failures} failures → {s.login_lockout_minutes} min</dd>
            </dl>
          </Card>
        </div>
      )}
    </>
  );
}
