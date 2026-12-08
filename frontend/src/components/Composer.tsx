import { AnimatePresence, motion } from 'framer-motion';
import { ArrowUp, Keyboard, Loader2, Mic, Square, X } from 'lucide-react';
import { useEffect, useRef, type RefObject } from 'react';
import { isTouchDevice } from '../lib/viewport';
import Waveform from './Waveform';

export type VoiceState = 'idle' | 'requesting' | 'recording' | 'transcribing';
export type InputMode = 'type' | 'talk';

interface Props {
  draft: string;
  onDraft: (v: string) => void;
  onSubmit: (text: string) => void;
  running: boolean;
  stopping?: boolean;
  onCancelRun: () => void;
  mode: InputMode;
  onMode: (m: InputMode) => void;
  voiceState: VoiceState;
  elapsed: number;
  maxSeconds: number;
  analyserRef: RefObject<AnalyserNode | null>;
  onMicStart: () => void;
  onMicStop: () => void;
  onMicCancel: () => void;
  placeholder: string;
  autoFocus?: boolean;
}

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

export default function Composer(p: Props) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const capturing = p.voiceState === 'recording' || p.voiceState === 'requesting' || p.voiceState === 'transcribing';

  useEffect(() => {
    const el = ta.current;
    if (!el) return;
    el.style.height = 'auto';
    // Never let the box take more than ~30% of a short screen (phones in landscape).
    el.style.height = `${Math.min(el.scrollHeight, 220, Math.max(72, window.innerHeight * 0.3))}px`;
  }, [p.draft]);

  const send = () => {
    const text = p.draft.trim();
    if (text && !p.running) {
      p.onSubmit(text);
      // On phones, close the keyboard so the agents' progress is visible.
      if (isTouchDevice()) ta.current?.blur();
    }
  };

  return (
    <div className="glass hairline-glow relative overflow-hidden rounded-[22px] transition-shadow focus-within:shadow-[0_0_0_1px_rgba(59,232,255,0.35),0_0_50px_-12px_rgba(59,232,255,0.45)]">
      <AnimatePresence mode="wait" initial={false}>
        {capturing ? (
          <motion.div key="voice" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="flex items-center gap-3 px-4 py-3.5 sm:gap-4 sm:px-5" role="status" aria-live="polite">
            <span className="relative flex h-3 w-3 shrink-0">
              {p.voiceState === 'recording' && <span className="absolute inset-0 animate-ping rounded-full bg-rose opacity-70" />}
              <span className={`relative h-3 w-3 rounded-full ${p.voiceState === 'recording' ? 'bg-rose' : 'bg-ion'}`} />
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline justify-between gap-3">
                <p className="text-sm font-medium text-signal">
                  {p.voiceState === 'requesting' && 'Waiting for microphone permission…'}
                  {p.voiceState === 'recording' && 'Listening'}
                  {p.voiceState === 'transcribing' && 'Transcribing your request…'}
                </p>
                {p.voiceState === 'recording' && (
                  <span className="font-mono text-xs tabular-nums text-haze">{fmt(p.elapsed)} / {fmt(p.maxSeconds)}</span>
                )}
              </div>
              <div className="mt-1.5 h-9">
                {p.voiceState === 'transcribing'
                  ? <div className="flex h-full items-center"><div className="h-0.5 w-full overflow-hidden rounded bg-line"><motion.div className="h-full w-1/3 bg-ion" animate={{ x: ['-100%', '300%'] }} transition={{ duration: 1.2, repeat: Infinity, ease: 'easeInOut' }} /></div></div>
                  : <Waveform analyserRef={p.analyserRef} active={p.voiceState === 'recording'} />}
              </div>
            </div>
            {p.voiceState !== 'transcribing' && (
              <>
                <button type="button" onClick={p.onMicCancel} className="btn-ghost flex h-10 w-10 shrink-0 items-center justify-center rounded-full" aria-label="Cancel recording">
                  <X size={16} />
                </button>
                <button type="button" onClick={p.onMicStop} disabled={p.voiceState !== 'recording'}
                  className="btn-primary flex h-11 shrink-0 items-center gap-2 rounded-full px-4 text-sm" aria-label="Stop and send">
                  <Square size={13} fill="currentColor" /> <span className="hidden sm:inline">Done</span>
                </button>
              </>
            )}
            {p.voiceState === 'transcribing' && <Loader2 size={18} className="animate-spin text-ion" />}
          </motion.div>
        ) : p.mode === 'talk' ? (
          <motion.div key="talk" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
            className="flex items-center gap-4 px-4 py-3.5 sm:px-5">
            <MicButton onClick={p.onMicStart} disabled={p.running} big />
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-signal">{p.running ? 'Agents are working on your last request' : 'Tap the microphone and describe what to build'}</p>
              <p className="text-xs text-haze">Chef transcribes your voice and runs it through the same agent pipeline.</p>
            </div>
            <ModeSwitch mode={p.mode} onMode={p.onMode} />
          </motion.div>
        ) : (
          <motion.div key="type" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <label htmlFor="composer" className="sr-only">Describe the software to build</label>
            <textarea
              id="composer"
              ref={ta}
              // Never pop the keyboard up on page load on phones; it would cover the screen.
              autoFocus={p.autoFocus && !isTouchDevice()}
              enterKeyHint="send"
              value={p.draft}
              onChange={(e) => p.onDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
              }}
              placeholder={p.placeholder}
              rows={2}
              maxLength={6000}
              className="block w-full resize-none bg-transparent px-5 pt-4 pb-1 short:pt-2.5 text-[15px] leading-relaxed text-signal placeholder:text-dim focus:outline-none focus-visible:outline-none"
            />
            <div className="flex items-center gap-2 px-3 pb-3 short:pb-2 sm:px-4">
              <MicButton onClick={p.onMicStart} disabled={p.running} />
              <ModeSwitch mode={p.mode} onMode={p.onMode} />
              <span className="ml-auto hidden text-xs text-dim md:inline touch:hidden">Enter to send, Shift+Enter for a new line</span>
              {p.running ? (
                <button type="button" onClick={p.onCancelRun} disabled={p.stopping} className="btn-ghost ml-auto flex h-10 items-center gap-2 rounded-full px-4 text-sm md:ml-3 touch:ml-auto">
                  {p.stopping ? <><Loader2 size={13} className="animate-spin" /> Stopping…</> : <><Square size={12} fill="currentColor" /> Stop run</>}
                </button>
              ) : (
                <button type="button" onClick={send} disabled={!p.draft.trim()} aria-label="Send request"
                  className="btn-primary ml-auto flex h-10 w-10 items-center justify-center rounded-full md:ml-3 touch:ml-auto">
                  <ArrowUp size={18} strokeWidth={2.5} />
                </button>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function MicButton({ onClick, disabled, big }: { onClick: () => void; disabled?: boolean; big?: boolean }) {
  const size = big ? 'h-14 w-14' : 'h-10 w-10';
  return (
    <motion.button
      type="button"
      onClick={onClick}
      disabled={disabled}
      whileTap={{ scale: 0.92 }}
      aria-label="Speak your request"
      title="Speak your request"
      className={`group relative flex ${size} shrink-0 items-center justify-center rounded-full border border-ion/30 bg-ion/10 text-ion transition-colors hover:bg-ion/20 disabled:cursor-not-allowed disabled:opacity-40`}
    >
      {big && !disabled && (
        <>
          <span className="absolute inset-0 rounded-full border border-ion/40 animate-[ping_2.4s_ease-out_infinite]" />
          <span className="absolute -inset-1.5 rounded-full border border-ion/15" />
        </>
      )}
      <Mic size={big ? 22 : 17} />
    </motion.button>
  );
}

function ModeSwitch({ mode, onMode }: { mode: InputMode; onMode: (m: InputMode) => void }) {
  return (
    <div className="flex rounded-full border border-line p-0.5" role="radiogroup" aria-label="Input mode">
      {(['type', 'talk'] as const).map((m) => (
        <button key={m} type="button" role="radio" aria-checked={mode === m} onClick={() => onMode(m)}
          title={m === 'type' ? 'Type your requests' : 'Speak your requests'}
          className={`flex h-8 w-8 items-center justify-center rounded-full transition-colors ${mode === m ? 'bg-ion/15 text-ion' : 'text-dim hover:text-haze'}`}>
          {m === 'type' ? <Keyboard size={15} /> : <Mic size={15} />}
        </button>
      ))}
    </div>
  );
}
