// Folds real backend stream events into UI state. Nothing here is time-driven:
// if the backend does not emit it, the UI does not show it.
import { AGENT_BY_ID, isAgent } from './agents';
import type { AgentId, ChefErrorInfo, ChefEvent, Issue, Plan, ProjectDetail, RunRecord, Task } from './types';

export type AgentStatus = 'idle' | 'active' | 'done' | 'error';

export interface AgentState {
  status: AgentStatus;
  activity: string;
  calls: number;
  tokens: number;
  retries: number;
  busyMs: number;
}

export interface TaskState extends Task {
  status: 'pending' | 'active' | 'done';
  kind: 'build' | 'repair';
  round: number;
  lines?: number;
  summary?: string;
  duration_ms?: number;
}

export interface Handoff { id: string; source: AgentId; target: AgentId | 'finalize'; message: string; ts: number }

export interface Report { round: number; passed: boolean; summary: string; stage: 'static' | 'review'; issues: Issue[]; ts: number }

export type TimelineKind = 'activity' | 'handoff' | 'success' | 'warning' | 'error' | 'retry';

export interface TimelineItem { id: string; ts: number; agent?: AgentId; kind: TimelineKind; text: string; detail?: string }

export type RunPhase = 'idle' | 'connecting' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface RunState {
  phase: RunPhase;
  runId?: string;
  projectId?: string;
  mode?: 'create' | 'modify';
  prompt?: string;
  startedAt?: number;
  activeAgent: AgentId | null;
  agents: Record<AgentId, AgentState>;
  plan?: Plan;
  contract?: string;
  tasks: TaskState[];
  reports: Report[];
  handoffs: Handoff[];
  timeline: TimelineItem[];
  repairRound: number;
  stopping: boolean;
  result?: { run: RunRecord; project: ProjectDetail };
  error?: ChefErrorInfo;
}

const freshAgents = (): Record<AgentId, AgentState> => ({
  planner: { status: 'idle', activity: '', calls: 0, tokens: 0, retries: 0, busyMs: 0 },
  architect: { status: 'idle', activity: '', calls: 0, tokens: 0, retries: 0, busyMs: 0 },
  coder: { status: 'idle', activity: '', calls: 0, tokens: 0, retries: 0, busyMs: 0 },
  validator: { status: 'idle', activity: '', calls: 0, tokens: 0, retries: 0, busyMs: 0 },
});

export const initialRun: RunState = {
  phase: 'idle',
  activeAgent: null,
  agents: freshAgents(),
  tasks: [],
  reports: [],
  handoffs: [],
  timeline: [],
  repairRound: 0,
  stopping: false,
};

export type RunAction =
  | { type: 'connect'; prompt: string; projectId?: string }
  | { type: 'event'; event: ChefEvent }
  | { type: 'socket_lost' }
  | { type: 'stopping' }
  | { type: 'reset' };

let seq = 0;
const uid = () => `${Date.now().toString(36)}-${(seq++).toString(36)}`;

function log(s: RunState, item: Omit<TimelineItem, 'id'>): TimelineItem[] {
  return [...s.timeline, { ...item, id: uid() }].slice(-400);
}

function setAgent(s: RunState, id: AgentId, patch: Partial<AgentState>): Record<AgentId, AgentState> {
  return { ...s.agents, [id]: { ...s.agents[id], ...patch } };
}

export function runReducer(s: RunState, action: RunAction): RunState {
  switch (action.type) {
    case 'reset':
      return initialRun;
    case 'connect':
      return { ...initialRun, agents: freshAgents(), phase: 'connecting', prompt: action.prompt, projectId: action.projectId };
    case 'stopping':
      return s.phase === 'running' || s.phase === 'connecting'
        ? { ...s, stopping: true, timeline: log(s, { ts: Date.now(), kind: 'warning', text: 'Stop requested; finishing the current model call first' }) }
        : s;
    case 'socket_lost':
      if (s.phase !== 'running' && s.phase !== 'connecting') return s;
      return {
        ...s,
        phase: 'failed',
        activeAgent: null,
        error: { code: 'connection_lost', message: 'Lost connection to Chef’s server before the run finished.', retryable: true },
        timeline: log(s, { ts: Date.now(), kind: 'error', text: 'Connection to the server was lost' }),
      };
    case 'event':
      return applyEvent(s, action.event);
  }
}

function applyEvent(s: RunState, e: ChefEvent): RunState {
  switch (e.type) {
    case 'heartbeat':
      return s;

    case 'run_started':
      return {
        ...s,
        phase: 'running',
        runId: e.run_id,
        projectId: e.project_id,
        mode: e.mode,
        prompt: e.prompt,
        startedAt: e.ts,
        timeline: log(s, { ts: e.ts, kind: 'activity', text: e.mode === 'modify' ? 'Follow-up run started on the existing project' : 'New project run started' }),
      };

    case 'agent_started': {
      let agents = s.agents;
      if (s.activeAgent && s.activeAgent !== e.agent && agents[s.activeAgent].status === 'active') {
        agents = { ...agents, [s.activeAgent]: { ...agents[s.activeAgent], status: 'done' } };
      }
      agents = { ...agents, [e.agent]: { ...agents[e.agent], status: 'active', activity: e.activity } };
      return { ...s, agents, activeAgent: e.agent, timeline: log(s, { ts: e.ts, agent: e.agent, kind: 'activity', text: e.activity }) };
    }

    case 'node_completed': {
      if (e.node === 'finalize') {
        const agents = { ...s.agents };
        (Object.keys(agents) as AgentId[]).forEach((k) => {
          if (agents[k].status === 'active') agents[k] = { ...agents[k], status: 'done' };
        });
        return { ...s, agents, activeAgent: null };
      }
      if (!isAgent(e.node)) return s;
      // The coder node completes once per task; it stays active while work is queued.
      if (e.node === 'coder' && s.tasks.some((t) => t.status !== 'done')) return s;
      return { ...s, agents: setAgent(s, e.node, { status: 'done' }) };
    }

    case 'llm_call': {
      const a = s.agents[e.agent];
      return {
        ...s,
        agents: setAgent(s, e.agent, { calls: a.calls + 1, tokens: a.tokens + e.input_tokens + e.output_tokens, busyMs: a.busyMs + e.duration_ms }),
      };
    }

    case 'llm_retry':
      return {
        ...s,
        agents: setAgent(s, e.agent, { retries: s.agents[e.agent].retries + 1 }),
        timeline: log(s, { ts: e.ts, agent: e.agent, kind: 'retry', text: `OpenAI was busy (${e.reason}); retrying in ${e.delay_s}s` }),
      };

    case 'validation_feedback':
      return {
        ...s,
        timeline: log(s, { ts: e.ts, agent: e.agent, kind: 'warning', text: `Output rejected by the schema check; asking ${AGENT_BY_ID[e.agent].name} to correct it`, detail: e.problems.join('\n') }),
      };

    case 'plan_ready':
      return {
        ...s,
        plan: e.plan,
        timeline: log(s, { ts: e.ts, agent: 'planner', kind: 'success', text: `Planned “${e.plan.name}”: ${e.plan.changed_files.length} file${e.plan.changed_files.length === 1 ? '' : 's'} to write`, detail: e.plan.change_summary }),
      };

    case 'tasks_ready':
      return {
        ...s,
        contract: e.contract,
        tasks: e.tasks.map((t) => ({ ...t, status: 'pending', kind: 'build', round: 0 })),
        timeline: log(s, { ts: e.ts, agent: 'architect', kind: 'success', text: `Broke the work into ${e.tasks.length} task${e.tasks.length === 1 ? '' : 's'} and wrote the integration contract` }),
      };

    case 'task_started':
      return {
        ...s,
        tasks: s.tasks.map((t) => (t.id === e.task_id ? { ...t, status: 'active' } : t)),
      };

    case 'task_completed':
      return {
        ...s,
        tasks: s.tasks.map((t) =>
          t.id === e.task_id ? { ...t, status: 'done', lines: e.lines, summary: e.summary, duration_ms: e.duration_ms } : t,
        ),
        timeline: log(s, { ts: e.ts, agent: 'coder', kind: 'success', text: `${e.kind === 'repair' ? 'Repaired' : 'Wrote'} ${e.filepath} (${e.lines} lines)`, detail: e.summary }),
      };

    case 'validation_stage':
      return s;

    case 'validation_report': {
      const errors = e.issues.filter((i) => i.severity === 'error').length;
      const warnings = e.issues.length - errors;
      const text = e.passed
        ? `Validation passed${warnings ? ` with ${warnings} suggestion${warnings === 1 ? '' : 's'}` : ''}`
        : `Found ${errors} blocking issue${errors === 1 ? '' : 's'} (${e.stage === 'static' ? 'static checks' : 'code review'})`;
      return {
        ...s,
        reports: [...s.reports, { round: e.round, passed: e.passed, summary: e.summary, stage: e.stage, issues: e.issues, ts: e.ts }],
        timeline: log(s, { ts: e.ts, agent: 'validator', kind: e.passed ? 'success' : 'warning', text, detail: e.summary }),
      };
    }

    case 'repair_scheduled':
      return {
        ...s,
        repairRound: e.round,
        tasks: [...s.tasks, ...e.tasks.map((t) => ({ ...t, status: 'pending' as const, kind: 'repair' as const, round: e.round }))],
        agents: setAgent(s, 'coder', { status: 'idle' }),
      };

    case 'handoff': {
      const h: Handoff = { id: uid(), source: e.source, target: e.target, message: e.message, ts: e.ts };
      const targetName = e.target === 'finalize' ? 'the final report' : AGENT_BY_ID[e.target].name;
      return {
        ...s,
        handoffs: [...s.handoffs, h].slice(-50),
        timeline: log(s, { ts: e.ts, agent: e.source, kind: 'handoff', text: `Handed off to ${targetName}`, detail: e.message }),
      };
    }

    case 'run_completed':
      return {
        ...s,
        phase: 'completed',
        activeAgent: null,
        result: { run: e.run, project: e.project },
        timeline: log(s, { ts: e.ts, kind: e.run.validation_passed ? 'success' : 'warning', text: e.run.summary }),
      };

    case 'error': {
      const cancelled = e.code === 'cancelled';
      const agents = { ...s.agents };
      if (s.activeAgent) agents[s.activeAgent] = { ...agents[s.activeAgent], status: cancelled ? 'idle' : 'error' };
      return {
        ...s,
        phase: cancelled ? 'cancelled' : 'failed',
        activeAgent: null,
        agents,
        error: { code: e.code, message: e.message, retryable: e.retryable },
        timeline: log(s, { ts: e.ts, kind: 'error', text: e.message }),
      };
    }
  }
}

export function taskProgress(s: RunState) {
  const total = s.tasks.length;
  const done = s.tasks.filter((t) => t.status === 'done').length;
  return { total, done };
}
