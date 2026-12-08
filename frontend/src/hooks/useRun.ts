import { useCallback, useEffect, useReducer, useRef } from 'react';
import { WS_URL } from '../lib/api';
import { initialRun, runReducer } from '../lib/runReducer';
import type { ChefEvent } from '../lib/types';

/** One WebSocket per run. Every state change comes from a backend event. */
export function useRun(onEvent?: (e: ChefEvent) => void) {
  const [state, dispatch] = useReducer(runReducer, initialRun);
  const wsRef = useRef<WebSocket | null>(null);
  const finishedRef = useRef(false);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  const start = useCallback((prompt: string, opts: { projectId?: string; maxRepairRounds?: number; viaVoice?: boolean } = {}) => {
    wsRef.current?.close();
    finishedRef.current = false;
    dispatch({ type: 'connect', prompt, projectId: opts.projectId });
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;

    ws.onopen = () => {
      ws.send(JSON.stringify({
        action: 'run',
        prompt,
        project_id: opts.projectId ?? null,
        max_repair_rounds: opts.maxRepairRounds ?? null,
        via_voice: !!opts.viaVoice,
      }));
    };
    ws.onmessage = (msg) => {
      let event: ChefEvent;
      try {
        event = JSON.parse(msg.data);
      } catch {
        return;
      }
      if (event.type === 'run_completed' || event.type === 'error') finishedRef.current = true;
      dispatch({ type: 'event', event });
      onEventRef.current?.(event);
    };
    ws.onclose = () => {
      if (wsRef.current === ws && !finishedRef.current) dispatch({ type: 'socket_lost' });
    };
  }, []);

  const cancel = useCallback(() => {
    const ws = wsRef.current;
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: 'cancel' }));
      dispatch({ type: 'stopping' });
    }
  }, []);

  const reset = useCallback(() => {
    finishedRef.current = true;
    wsRef.current?.close();
    wsRef.current = null;
    dispatch({ type: 'reset' });
  }, []);

  useEffect(() => () => wsRef.current?.close(), []);

  return { run: state, start, cancel, reset };
}
