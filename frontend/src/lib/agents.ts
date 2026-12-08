import type { AgentId } from './types';

export interface AgentMeta {
  id: AgentId;
  name: string;
  role: string;
  color: string;
}

export const AGENTS: AgentMeta[] = [
  { id: 'planner', name: 'Planner', role: 'Turns your request into a project plan', color: '#3BE8FF' },
  { id: 'architect', name: 'Architect', role: 'Defines the shared contract and task order', color: '#9B6BFF' },
  { id: 'coder', name: 'Coder', role: 'Writes each file with full project context', color: '#4C7DFF' },
  { id: 'validator', name: 'Validator', role: 'Checks the code and sends fixes back', color: '#4ADE9B' },
];

export const AGENT_BY_ID = Object.fromEntries(AGENTS.map((a) => [a.id, a])) as Record<AgentId, AgentMeta>;

export const isAgent = (v: unknown): v is AgentId => typeof v === 'string' && v in AGENT_BY_ID;
