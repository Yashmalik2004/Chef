import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { AlertTriangle, Check } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { AGENTS, AGENT_BY_ID } from '../lib/agents';
import type { AgentState, Handoff } from '../lib/runReducer';
import type { AgentId } from '../lib/types';

type Pt = { x: number; y: number };

// Positions in percent of the stage. The core sits at the centre.
const POS: Record<AgentId | 'center', Pt> = {
  planner: { x: 20, y: 18 },
  architect: { x: 80, y: 18 },
  coder: { x: 80, y: 82 },
  validator: { x: 20, y: 82 },
  center: { x: 50, y: 50 },
};

interface Edge { id: string; from: AgentId | 'center'; to: AgentId | 'center'; ctrl: Pt }

const EDGES: Edge[] = [
  { id: 'planner-architect', from: 'planner', to: 'architect', ctrl: { x: 50, y: 2 } },
  { id: 'architect-coder', from: 'architect', to: 'coder', ctrl: { x: 96, y: 50 } },
  { id: 'coder-validator', from: 'coder', to: 'validator', ctrl: { x: 50, y: 98 } },
  { id: 'validator-coder', from: 'validator', to: 'coder', ctrl: { x: 50, y: 70 } },
  { id: 'validator-center', from: 'validator', to: 'center', ctrl: { x: 30, y: 62 } },
];

function edgeFor(source: AgentId, target: AgentId | 'finalize'): Edge | undefined {
  const to = target === 'finalize' ? 'center' : target;
  return EDGES.find((e) => e.from === source && e.to === to);
}

const bez = (a: Pt, c: Pt, b: Pt, t: number): Pt => ({
  x: (1 - t) ** 2 * a.x + 2 * (1 - t) * t * c.x + t ** 2 * b.x,
  y: (1 - t) ** 2 * a.y + 2 * (1 - t) * t * c.y + t ** 2 * b.y,
});

function Packet({ handoff, onDone }: { handoff: Handoff; onDone: () => void }) {
  const edge = edgeFor(handoff.source, handoff.target);
  const [t, setT] = useState(0);
  const reduce = useReducedMotion();
  useEffect(() => {
    if (!edge) return onDone();
    const duration = reduce ? 1 : 1300;
    const began = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - began) / duration);
      setT(1 - (1 - p) ** 3);
      if (p < 1) raf = requestAnimationFrame(step);
      else onDone();
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!edge) return null;
  const color = AGENT_BY_ID[handoff.source].color;
  const trail = [0, 0.04, 0.08, 0.12].map((d) => bez(POS[edge.from], edge.ctrl, POS[edge.to], Math.max(0, t - d)));
  return (
    <>
      {trail.map((p, i) => (
        <span
          key={i}
          className="pointer-events-none absolute rounded-full"
          style={{
            left: `${p.x}%`, top: `${p.y}%`,
            width: 10 - i * 2, height: 10 - i * 2,
            transform: 'translate(-50%, -50%)',
            background: color,
            opacity: 1 - i * 0.25,
            boxShadow: i === 0 ? `0 0 14px 4px ${color}` : 'none',
          }}
        />
      ))}
    </>
  );
}

interface NodeProps {
  id: AgentId;
  state: AgentState;
  selected: boolean;
  onSelect: (id: AgentId) => void;
}

function AgentNode({ id, state, selected, onSelect }: NodeProps) {
  const meta = AGENT_BY_ID[id];
  const p = POS[id];
  const active = state.status === 'active';
  let badge: ReactNode = null;
  if (state.status === 'done') badge = <Check size={11} strokeWidth={3} />;
  if (state.status === 'error') badge = <AlertTriangle size={11} />;
  const statusText =
    state.status === 'active' ? state.activity
      : state.status === 'done' ? 'Finished'
        : state.status === 'error' ? 'Stopped on an error'
          : meta.role;

  return (
    <button
      type="button"
      onClick={() => onSelect(id)}
      aria-pressed={selected}
      aria-label={`${meta.name}: ${statusText}`}
      className="group absolute z-10 w-[min(38%,210px)] -translate-x-1/2 -translate-y-1/2 text-left"
      style={{ left: `${p.x}%`, top: `${p.y}%` }}
    >
      <div
        className={`glass rounded-2xl px-3 py-2.5 transition-[border-color,box-shadow] duration-300 sm:px-3.5 sm:py-3 ${selected ? 'hairline-glow' : ''}`}
        style={{
          borderColor: active ? `${meta.color}88` : undefined,
          boxShadow: active ? `0 0 0 1px ${meta.color}33, 0 0 40px -6px ${meta.color}88` : undefined,
        }}
      >
        <div className="flex items-center gap-2.5">
          <span className="relative flex h-2.5 w-2.5 shrink-0">
            {active && (
              <span className="absolute inset-0 animate-ping rounded-full opacity-70" style={{ background: meta.color }} />
            )}
            <span
              className="relative h-2.5 w-2.5 rounded-full"
              style={{ background: state.status === 'idle' ? `${meta.color}55` : meta.color, boxShadow: active ? `0 0 10px ${meta.color}` : undefined }}
            />
          </span>
          <span className="text-[13px] font-semibold text-signal sm:text-sm">{meta.name}</span>
          {badge && (
            <span className="ml-auto flex h-4 w-4 items-center justify-center rounded-full"
              style={{ background: state.status === 'error' ? '#ff5c7a33' : `${meta.color}26`, color: state.status === 'error' ? '#ff5c7a' : meta.color }}>
              {badge}
            </span>
          )}
        </div>
        <p className="mt-1 line-clamp-2 hidden text-[12px] leading-snug text-haze sm:block">{statusText}</p>
        {state.calls > 0 && (
          <p className="mt-1.5 hidden text-[11px] text-dim sm:block">
            {state.calls} model call{state.calls === 1 ? '' : 's'}, {state.tokens.toLocaleString()} tokens
            {state.retries ? `, ${state.retries} retr${state.retries === 1 ? 'y' : 'ies'}` : ''}
          </p>
        )}
      </div>
    </button>
  );
}

interface NetworkProps {
  agents: Record<AgentId, AgentState>;
  activeAgent: AgentId | null;
  handoffs: Handoff[];
  selected: AgentId | null;
  onSelect: (id: AgentId) => void;
  children?: ReactNode; // the 3D core
}

export default function AgentNetwork({ agents, activeAgent, handoffs, selected, onSelect, children }: NetworkProps) {
  // Only animate handoffs that arrive while mounted, never replay history.
  const seen = useRef(new Set(handoffs.map((h) => h.id)));
  const [inFlight, setInFlight] = useState<Handoff[]>([]);
  const [recentEdge, setRecentEdge] = useState<string | null>(null);

  useEffect(() => {
    const fresh = handoffs.filter((h) => !seen.current.has(h.id));
    if (!fresh.length) return;
    fresh.forEach((h) => seen.current.add(h.id));
    setInFlight((f) => [...f, ...fresh]);
    const last = fresh[fresh.length - 1];
    setRecentEdge(edgeFor(last.source, last.target)?.id ?? null);
  }, [handoffs]);

  return (
    <div className="relative h-full w-full">
      <div className="absolute inset-[12%_20%]">{children}</div>

      <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden>
        <defs>
          {EDGES.map((e) => {
            const from = e.from === 'center' ? '#3be8ff' : AGENT_BY_ID[e.from].color;
            const to = e.to === 'center' ? '#3be8ff' : AGENT_BY_ID[e.to].color;
            return (
              <linearGradient key={e.id} id={`g-${e.id}`} gradientUnits="userSpaceOnUse"
                x1={POS[e.from].x} y1={POS[e.from].y} x2={POS[e.to].x} y2={POS[e.to].y}>
                <stop offset="0%" stopColor={from} />
                <stop offset="100%" stopColor={to} />
              </linearGradient>
            );
          })}
        </defs>
        {AGENTS.map((a) => (
          <line key={a.id} x1={POS[a.id].x} y1={POS[a.id].y} x2={50} y2={50}
            stroke={a.color} strokeOpacity={activeAgent === a.id ? 0.35 : 0.07}
            strokeWidth={1} vectorEffect="non-scaling-stroke" strokeDasharray="2 6" />
        ))}
        {EDGES.map((e) => {
          const hot = recentEdge === e.id || (activeAgent !== null && e.to === activeAgent && e.from !== 'center');
          return (
            <path key={e.id}
              d={`M ${POS[e.from].x} ${POS[e.from].y} Q ${e.ctrl.x} ${e.ctrl.y} ${POS[e.to].x} ${POS[e.to].y}`}
              fill="none" stroke={`url(#g-${e.id})`} strokeOpacity={hot ? 0.9 : 0.18}
              strokeWidth={hot ? 1.6 : 1} vectorEffect="non-scaling-stroke"
              style={{ transition: 'stroke-opacity .5s ease' }} />
          );
        })}
      </svg>

      <div className="pointer-events-none absolute inset-0">
        <AnimatePresence>
          {inFlight.map((h) => (
            <motion.div key={h.id} exit={{ opacity: 0 }}>
              <Packet handoff={h} onDone={() => setInFlight((f) => f.filter((x) => x.id !== h.id))} />
            </motion.div>
          ))}
        </AnimatePresence>
      </div>

      {AGENTS.map((a) => (
        <AgentNode key={a.id} id={a.id} state={agents[a.id]} selected={selected === a.id} onSelect={onSelect} />
      ))}
    </div>
  );
}
