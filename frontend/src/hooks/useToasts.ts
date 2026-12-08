import { useCallback, useState } from 'react';

export type ToastTone = 'info' | 'success' | 'error';
export interface Toast { id: number; tone: ToastTone; text: string }

let next = 1;

export function useToasts() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const push = useCallback((tone: ToastTone, text: string, ms = 5000) => {
    const id = next++;
    setToasts((t) => [...t.slice(-3), { id, tone, text }]);
    window.setTimeout(() => dismiss(id), ms);
  }, [dismiss]);
  return { toasts, push, dismiss };
}
