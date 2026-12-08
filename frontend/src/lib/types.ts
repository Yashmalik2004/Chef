// Mirrors the backend contracts in agent/states.py, agent/workspace.py and agent/graph.py.

export type AgentId = 'planner' | 'architect' | 'coder' | 'validator';

export interface PlannedFile { path: string; purpose: string }

export interface Plan {
  name: string;
  description: string;
  techstack: string;
  features: string[];
  files: PlannedFile[];
  changed_files: string[];
  change_summary: string;
  run_instructions: string;
  assumptions: string[];
}

export interface Task {
  id: string;
  filepath: string;
  action: 'create' | 'modify';
  title: string;
  task_description: string;
  depends_on: string[];
  acceptance_criteria: string[];
}

export interface Issue {
  filepath: string;
  severity: 'error' | 'warning';
  category: string;
  description: string;
  fix_instruction: string;
}

export type RunStatus = 'running' | 'completed' | 'completed_with_issues' | 'failed' | 'cancelled';

export interface RunRecord {
  run_id: string;
  prompt: string;
  mode: 'create' | 'modify';
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  elapsed_s: number | null;
  files_changed: string[];
  repair_rounds: number;
  validation_passed: boolean | null;
  issues: Issue[];
  summary: string;
  error: ChefErrorInfo | null;
  tokens: Record<string, number>;
  via_voice?: boolean;
  credential_source?: 'platform' | 'user';
  model?: string;
}

export interface ProjectCard {
  id: string;
  name: string;
  description: string;
  techstack: string;
  created_at: string;
  updated_at: string;
  run_count: number;
  file_count: number;
  last_status: RunStatus | null;
  running?: boolean;
}

export interface FileEntry { path: string; size: number; summary: string }

export interface ProjectDetail {
  id: string;
  name: string;
  description: string;
  techstack: string;
  created_at: string;
  updated_at: string;
  plan: Plan | null;
  integration_contract: string;
  file_summaries: Record<string, string>;
  runs: RunRecord[];
  files: FileEntry[];
  path: string;
}

export interface ChefErrorInfo { code: string; message: string; retryable: boolean }

export interface PublicConfig {
  model: string;
  stt_model: string;
  tts_model: string;
  tts_voice: string;
  max_repair_rounds: number;
  max_files: number;
  email_verification: boolean;
  environment: string;
  api_keys_supported: boolean;
}

// ── Accounts ────────────────────────────────────────────────────────────────
export type Role = 'admin' | 'user';

export interface User {
  id: string;
  full_name: string;
  email: string;
  role: Role;
  is_active: boolean;
  email_verified: boolean;
  must_change_password: boolean;
  created_at: string | null;
  last_login_at: string | null;
}

export interface ApiKeyView {
  mode: 'platform' | 'personal';
  configured: boolean;
  status: 'valid' | 'invalid' | 'unverified' | 'platform' | null;
  hint: string | null;
  last_validated_at: string | null;
}

export interface Me {
  user: User;
  csrf_token: string;
  api_key: ApiKeyView;
  email_verification: { available: boolean; required: boolean };
  verification_email_sent?: boolean;
}

export interface MyUsage {
  window_days: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost: number | null;
  runs: Partial<Record<RunStatus, number>>;
  projects: number;
}

// ── Admin ───────────────────────────────────────────────────────────────────
export type Range = '7d' | '30d' | '90d' | '12m' | 'all';
export type Granularity = 'day' | 'week' | 'month';

export interface Overview {
  total_users: number; active_accounts: number; admins: number;
  new_today: number; new_7d: number; new_30d: number;
  active_users_7d: number; active_users_30d: number;
  total_projects: number; total_runs: number; runs_in_progress: number;
  total_agent_executions: number; input_tokens: number; output_tokens: number;
  users_with_api_key: number; generated_at: string;
}

export interface SeriesPoint { bucket: string; value: number; cumulative?: number }

export interface Registrations {
  range: Range; granularity: Granularity; start: string; end: string;
  series: SeriesPoint[]; total: number; baseline: number;
  growth: { previous: number; current: number; pct: number | null } | null;
}

export interface SourceUsage { input_tokens: number; output_tokens: number; records: number; estimated_cost: number | null }

export interface UsageAnalytics {
  range: Range; granularity: Granularity; start: string; end: string;
  projects: SeriesPoint[];
  runs: ({ bucket: string } & Record<RunStatus, number>)[];
  run_totals: Record<RunStatus, number>;
  avg_run_duration_s: number | null;
  tokens: { bucket: string; platform: number; user: number }[];
  by_source: { platform: SourceUsage; user: SourceUsage };
  pricing_configured: boolean;
  estimated_cost: number | null;
}

export interface AgentStat {
  agent: AgentId; executions: number; succeeded: number; failed: number; cancelled: number;
  avg_duration_ms: number | null; p95_duration_ms: number | null; tokens: number;
}

export interface AgentAnalytics {
  range: Range; agents: AgentStat[];
  failure_reasons: { code: string; count: number }[];
  avg_repair_rounds: number | null; finished_runs: number; validation_passed_runs: number;
}

export interface AdminUserRow extends User { projects: number; runs: number; has_api_key: boolean }

export interface AuditEventView {
  id: string; type: string; severity: 'info' | 'warning' | 'critical'; created_at: string;
  actor: string | null; target: string | null; actor_id: string | null; target_id: string | null;
  ip: string | null; details: Record<string, unknown>;
}

export interface AdminUserDetail {
  user: User;
  api_key: { configured: boolean; status: string | null };
  runs: Partial<Record<RunStatus, number>>;
  input_tokens: number; output_tokens: number; active_sessions: number; project_count: number; locked: boolean;
  recent_projects: { id: string; name: string; created_at: string; updated_at: string }[];
  recent_events: AuditEventView[];
}

export interface PlatformSettings {
  registration_open: boolean; environment: string; model: string; stt_model: string; tts_model: string;
  platform_key_configured: boolean; encryption_configured: boolean; email_configured: boolean;
  email_verification_required: boolean; pricing_configured: boolean;
  max_concurrent_runs: number; max_runs_per_user: number; session_idle_minutes: number;
  session_max_days: number; login_max_failures: number; login_lockout_minutes: number;
}

// ── Stream events (server → client) ─────────────────────────────────────────
interface Base { ts: number }

export type ChefEvent =
  | (Base & { type: 'run_started'; run_id: string; project_id: string; mode: 'create' | 'modify'; prompt: string; max_repair_rounds: number })
  | (Base & { type: 'agent_started'; agent: AgentId; activity: string })
  | (Base & { type: 'node_completed'; node: AgentId | 'finalize' })
  | (Base & { type: 'llm_call'; agent: AgentId; attempt: number; duration_ms: number; input_tokens: number; output_tokens: number })
  | (Base & { type: 'llm_retry'; agent: AgentId; attempt: number; reason: string; delay_s: number })
  | (Base & { type: 'validation_feedback'; agent: AgentId; attempt: number; problems: string[] })
  | (Base & { type: 'plan_ready'; agent: 'planner'; plan: Plan; duration_ms: number })
  | (Base & { type: 'tasks_ready'; agent: 'architect'; contract: string; tasks: Task[]; duration_ms: number })
  | (Base & { type: 'task_started'; agent: 'coder'; task_id: string; filepath: string; title: string; index: number; total: number; kind: 'build' | 'repair' })
  | (Base & { type: 'task_completed'; agent: 'coder'; task_id: string; filepath: string; kind: 'build' | 'repair'; bytes: number; lines: number; summary: string; duration_ms: number })
  | (Base & { type: 'validation_stage'; agent: 'validator'; stage: 'static'; round: number; passed: boolean; issue_count: number })
  | (Base & { type: 'validation_report'; agent: 'validator'; round: number; passed: boolean; summary: string; stage: 'static' | 'review'; issues: Issue[]; duration_ms: number })
  | (Base & { type: 'repair_scheduled'; agent: 'validator'; round: number; tasks: Task[] })
  | (Base & { type: 'handoff'; source: AgentId; target: AgentId | 'finalize'; message: string })
  | (Base & { type: 'run_completed'; run: RunRecord; project: ProjectDetail })
  | (Base & { type: 'error' } & ChefErrorInfo)
  | (Base & { type: 'heartbeat' });
