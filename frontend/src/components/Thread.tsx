import { AlertTriangle, CheckCircle2, Loader2, Mic, Square, Volume2, XCircle } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { AGENT_BY_ID } from '../lib/agents';
import { STATUS_META } from '../lib/format';
import { taskProgress, type RunState } from '../lib/runReducer';
import type { ProjectDetail, RunRecord } from '../lib/types';

interface Props {
  project: ProjectDetail | null;
  run: RunState;
  liveForProject: boolean;
  voicePrompts: Set<string>;
  speakingId: string | null;
  speechLoading: boolean;
  onSpeak: (id: string, text: string) => void;
  onStopSpeaking: () => void;
  onOpenFile: (path: string) => void;
}

export default function Thread(p: Props) {
  const end = useRef<HTMLDivElement>(null);
  const runs = p.project?.runs ?? [];
  const liveId = p.liveForProject ? p.run.runId : undefined;
  const showPendingLive = p.liveForProject && p.run.phase !== 'idle' && !runs.some((r) => r.run_id === liveId);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [runs.length, p.run.timeline.length, p.run.phase]);

  return (
    <div className="mx-auto w-full max-w-3xl space-y-5 px-1 py-4">
      {runs.map((r) => (
        <Exchange key={r.run_id} prompt={r.prompt} viaVoice={p.voicePrompts.has(r.prompt)}>
          {r.run_id === liveId && p.run.phase !== 'completed' ? <LiveReply run={p.run} /> : (
            <Reply
              run={r}
              live={r.run_id === liveId ? p.run : null}
              speaking={p.speakingId === r.run_id}
              speechLoading={p.speechLoading && p.speakingId === r.run_id}
              onSpeak={() => (p.speakingId === r.run_id ? p.onStopSpeaking() : p.onSpeak(r.run_id, spokenSummary(r)))}
              onOpenFile={p.onOpenFile}
            />
          )}
        </Exchange>
      ))}
      {showPendingLive && p.run.prompt && (
        <Exchange prompt={p.run.prompt} viaVoice={p.voicePrompts.has(p.run.prompt)}><LiveReply run={p.run} /></Exchange>
      )}
      <div ref={end} />
    </div>
  );
}

export function spokenSummary(r: RunRecord): string {
  if (r.status === 'failed') return `The run failed. ${r.error?.message ?? ''}`;
  if (r.status === 'cancelled') return 'The run was stopped.';
  const errs = r.issues.filter((i) => i.severity === 'error').length;
  const extra = errs ? ` The validator flagged ${errs} remaining issue${errs === 1 ? '' : 's'} to review.` : '';
  return `${r.summary}${extra}`;
}

function Exchange({ prompt, viaVoice, children }: { prompt: string; viaVoice: boolean; children: React.ReactNode }) {
  return (
    <div className="space-y-3">
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md border border-arc/25 bg-arc/[0.10] px-4 py-2.5 text-[14px] leading-relaxed text-signal">
          {viaVoice && <Mic size={12} className="mr-1.5 mb-0.5 inline text-ion" aria-label="Spoken request" />}
          {prompt}
        </div>
      </div>
      {children}
    </div>
  );
}

function LiveReply({ run }: { run: RunState }) {
  const { done, total } = taskProgress(run);
  const agent = run.activeAgent ? AGENT_BY_ID[run.activeAgent] : null;
  const failed = run.phase === 'failed' || run.phase === 'cancelled';
  return (
    <div className="glass max-w-[92%] rounded-2xl rounded-bl-md px-4 py-3.5" aria-live="polite">
      <div className="flex items-center gap-2.5 text-sm">
        {failed ? <XCircle size={16} className="text-rose" /> : <Loader2 size={16} className="animate-spin" style={{ color: agent?.color ?? '#3be8ff' }} />}
        <span className="font-medium" style={{ color: failed ? '#ff5c7a' : agent?.color }}>
          {failed ? (run.phase === 'cancelled' ? 'Stopped' : 'Run failed') : agent ? agent.name : 'Connecting to agents'}
        </span>
        {!failed && agent && <span className="truncate text-haze">{run.agents[agent.id].activity}</span>}
      </div>
      {failed && run.error && <p className="mt-2 text-sm text-haze">{run.error.message}</p>}
      {!failed && total > 0 && (
        <div className="mt-3">
          <div className="flex justify-between text-xs text-dim">
            <span>{done} of {total} tasks done{run.repairRound ? `, repair round ${run.repairRound}` : ''}</span>
          </div>
          <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-white/5">
            <div className="h-full rounded-full bg-gradient-to-r from-ion via-arc to-nebula transition-[width] duration-500" style={{ width: `${(done / total) * 100}%` }} />
          </div>
        </div>
      )}
    </div>
  );
}

interface ReplyProps {
  run: RunRecord;
  live: RunState | null;
  speaking: boolean;
  speechLoading: boolean;
  onSpeak: () => void;
  onOpenFile: (p: string) => void;
}

function Reply({ run, speaking, speechLoading, onSpeak, onOpenFile }: ReplyProps) {
  const meta = STATUS_META[run.status];
  const errors = run.issues.filter((i) => i.severity === 'error').length;
  const Icon = run.status === 'completed' ? CheckCircle2 : run.status === 'failed' ? XCircle : AlertTriangle;
  const text = run.status === 'failed' ? run.error?.message ?? 'The run failed.'
    : run.status === 'cancelled' ? 'You stopped this run. Files written before stopping were kept.'
      : run.status === 'running' ? 'This run was interrupted before it finished.'
        : run.summary;
  return (
    <div className="glass max-w-[92%] rounded-2xl rounded-bl-md px-4 py-3.5">
      <div className="flex items-start gap-2.5">
        <Icon size={16} className="mt-0.5 shrink-0" style={{ color: meta.color }} />
        <p className="flex-1 text-[14px] leading-relaxed text-signal">{text}</p>
        {(run.status === 'completed' || run.status === 'completed_with_issues' || run.status === 'failed') && (
          <button onClick={onSpeak} className="shrink-0 rounded-full p-1.5 text-dim hover:bg-white/5 hover:text-ion"
            aria-label={speaking ? 'Stop reading aloud' : 'Read this reply aloud'}>
            {speechLoading ? <Loader2 size={15} className="animate-spin" /> : speaking ? <Square size={13} fill="currentColor" /> : <Volume2 size={15} />}
          </button>
        )}
      </div>
      {run.files_changed.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5 pl-6">
          {run.files_changed.map((f) => (
            <button key={f} onClick={() => onOpenFile(f)} className="rounded-md border border-line bg-white/[0.02] px-2 py-0.5 font-mono text-[11.5px] text-haze hover:border-ion/40 hover:text-ion">
              {f}
            </button>
          ))}
        </div>
      )}
      {(errors > 0 || run.elapsed_s) && (
        <p className="mt-2.5 pl-6 text-xs text-dim">
          {errors > 0 && <span className="text-amber">{errors} issue{errors === 1 ? '' : 's'} left for review. </span>}
          {run.elapsed_s ? `Took ${run.elapsed_s}s` : ''}
          {run.repair_rounds ? `, including ${run.repair_rounds} repair round${run.repair_rounds === 1 ? '' : 's'}` : ''}.
        </p>
      )}
    </div>
  );
}
