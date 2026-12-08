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
  openai_configured: boolean;
  max_repair_rounds: number;
  max_files: number;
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
