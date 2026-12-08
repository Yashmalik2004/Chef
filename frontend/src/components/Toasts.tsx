import { AnimatePresence, motion } from 'framer-motion';
import { CheckCircle2, Info, X, XCircle } from 'lucide-react';
import type { Toast } from '../hooks/useToasts';

const ICON = { info: Info, success: CheckCircle2, error: XCircle };
const COLOR = { info: '#3be8ff', success: '#4ade9b', error: '#ff5c7a' };

export default function Toasts({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return (
    <div className="pointer-events-none fixed right-4 bottom-4 z-50 flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2" aria-live="polite">
      <AnimatePresence initial={false}>
        {toasts.map((t) => {
          const Icon = ICON[t.tone];
          return (
            <motion.div key={t.id} layout initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 40 }}
              className="glass pointer-events-auto flex items-start gap-3 rounded-2xl px-4 py-3" role={t.tone === 'error' ? 'alert' : 'status'}>
              <Icon size={17} style={{ color: COLOR[t.tone] }} className="mt-0.5 shrink-0" />
              <p className="flex-1 text-sm leading-snug text-signal">{t.text}</p>
              <button onClick={() => onDismiss(t.id)} className="text-dim hover:text-signal" aria-label="Dismiss"><X size={15} /></button>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
