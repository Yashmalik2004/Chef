import { AnimatePresence, motion } from 'framer-motion';
import { X } from 'lucide-react';
import { useEffect } from 'react';
import type { Settings } from '../hooks/useSettings';
import type { PublicConfig } from '../lib/types';

const VOICES = ['alloy', 'ash', 'ballad', 'coral', 'echo', 'fable', 'nova', 'onyx', 'sage', 'shimmer', 'verse'];

interface Props {
  open: boolean;
  onClose: () => void;
  settings: Settings;
  update: (p: Partial<Settings>) => void;
  config: PublicConfig | null;
  onPreviewVoice: () => void;
  /** Human-readable status of the key this account's runs use. */
  keyStatus: { label: string; ok: boolean };
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-3.5">
      <div>
        <p className="text-sm text-signal">{label}</p>
        {hint && <p className="mt-0.5 text-xs text-dim">{hint}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function Segmented<T extends string | number>({ value, options, onChange }: { value: T; options: { v: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div className="flex rounded-lg border border-line p-0.5">
      {options.map((o) => (
        <button key={String(o.v)} onClick={() => onChange(o.v)} aria-pressed={value === o.v}
          className={`rounded-md px-2.5 py-1 text-xs transition-colors ${value === o.v ? 'bg-ion/15 text-ion' : 'text-haze hover:text-signal'}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export default function SettingsSheet({ open, onClose, settings, update, config, onPreviewVoice, keyStatus }: Props) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div className="fixed inset-0 z-40 bg-black/50 backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.aside
            role="dialog" aria-modal="true" aria-label="Settings"
            initial={{ x: '100%' }} animate={{ x: 0 }} exit={{ x: '100%' }} transition={{ type: 'spring', damping: 32, stiffness: 320 }}
            className="glass fixed top-0 right-0 bottom-0 z-50 flex w-[min(420px,100vw)] flex-col rounded-l-3xl pb-[env(safe-area-inset-bottom)]"
          >
            <div className="flex items-center justify-between px-6 pt-6 pb-2">
              <h2 className="text-lg font-semibold tracking-tight">Settings</h2>
              <button onClick={onClose} className="rounded-full p-2 text-haze hover:bg-white/5 hover:text-signal" aria-label="Close settings"><X size={18} /></button>
            </div>
            <div className="flex-1 divide-y divide-line overflow-y-auto px-6">
              <section className="py-2">
                <h3 className="pt-3 text-[13px] font-medium text-ion">Voice</h3>
                <Row label="Read replies aloud" hint="Chef speaks a short summary when a run finishes.">
                  <Segmented value={settings.speakReplies} onChange={(v) => update({ speakReplies: v })}
                    options={[{ v: 'voice', label: 'After voice' }, { v: 'always', label: 'Always' }, { v: 'never', label: 'Never' }]} />
                </Row>
                <Row label="Send spoken requests right away" hint="Turn off to review the transcript before sending.">
                  <Segmented value={settings.autoSendVoice ? 'on' : 'off'} onChange={(v) => update({ autoSendVoice: v === 'on' })}
                    options={[{ v: 'on', label: 'On' }, { v: 'off', label: 'Off' }]} />
                </Row>
                <Row label="Voice">
                  <div className="flex items-center gap-2">
                    <select value={settings.voice} onChange={(e) => update({ voice: e.target.value })}
                      className="rounded-lg border border-line bg-abyss px-2.5 py-1.5 text-xs text-signal capitalize focus:outline-none">
                      {VOICES.map((v) => <option key={v} value={v}>{v}</option>)}
                    </select>
                    <button onClick={onPreviewVoice} className="btn-ghost rounded-lg px-2.5 py-1.5 text-xs">Preview</button>
                  </div>
                </Row>
              </section>
              <section className="py-2">
                <h3 className="pt-3 text-[13px] font-medium text-ion">Agents</h3>
                <Row label="Repair rounds" hint="How many times the Validator may send fixes back to the Coder.">
                  <Segmented value={settings.repairRounds ?? -1} onChange={(v) => update({ repairRounds: v === -1 ? null : v })}
                    options={[{ v: -1, label: `Default (${config?.max_repair_rounds ?? 2})` }, { v: 0, label: '0' }, { v: 1, label: '1' }, { v: 3, label: '3' }]} />
                </Row>
              </section>
              <section className="py-2">
                <h3 className="pt-3 text-[13px] font-medium text-ion">Display</h3>
                <Row label="3D effects" hint="Reduced uses fewer particles and less motion.">
                  <Segmented value={settings.effects} onChange={(v) => update({ effects: v })}
                    options={[{ v: 'full', label: 'Full' }, { v: 'reduced', label: 'Reduced' }]} />
                </Row>
              </section>
              <section className="py-4">
                <h3 className="text-[13px] font-medium text-ion">Models &amp; key</h3>
                {config ? (
                  <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-xs">
                    <dt className="text-dim">OpenAI key</dt><dd className={keyStatus.ok ? 'text-mint' : 'text-amber'}>{keyStatus.label}</dd>
                    <dt className="text-dim">Agent model</dt><dd className="font-mono text-signal">{config.model}</dd>
                    <dt className="text-dim">Speech to text</dt><dd className="font-mono text-signal">{config.stt_model}</dd>
                    <dt className="text-dim">Text to speech</dt><dd className="font-mono text-signal">{config.tts_model}</dd>
                    <dt className="text-dim">File limit</dt><dd className="text-signal">{config.max_files} per project</dd>
                  </dl>
                ) : <p className="mt-2 text-xs text-rose">The server is not reachable.</p>}
                <p className="mt-3 text-xs text-dim">Models are chosen by the platform operator.</p>
              </section>
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
