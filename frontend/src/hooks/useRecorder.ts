import { useCallback, useEffect, useRef, useState } from 'react';

export type RecorderState = 'idle' | 'requesting' | 'recording' | 'error';

const MAX_SECONDS = 120;

function pickMime(): string | undefined {
  const options = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
  return options.find((m) => typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(m));
}

/**
 * Captures microphone audio with MediaRecorder and exposes a live analyser
 * (for the waveform) and elapsed time. `stop()` resolves with the recording.
 */
export function useRecorder() {
  const [state, setState] = useState<RecorderState>('idle');
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const recRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | undefined>(undefined);
  const resolveRef = useRef<((b: Blob | null) => void) | null>(null);
  const discardRef = useRef(false);

  const cleanup = useCallback(() => {
    window.clearInterval(timerRef.current);
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    ctxRef.current?.close().catch(() => undefined);
    ctxRef.current = null;
    analyserRef.current = null;
    recRef.current = null;
  }, []);

  const start = useCallback(async () => {
    if (state === 'recording' || state === 'requesting') return;
    setError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('This browser cannot record audio. Try a current Chrome, Edge, Firefox or Safari.');
      setState('error');
      return;
    }
    setState('requesting');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      streamRef.current = stream;
      const ctx = new AudioContext();
      ctxRef.current = ctx;
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.75;
      ctx.createMediaStreamSource(stream).connect(analyser);
      analyserRef.current = analyser;

      const mime = pickMime();
      const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      recRef.current = rec;
      chunksRef.current = [];
      discardRef.current = false;
      rec.ondataavailable = (e) => e.data.size && chunksRef.current.push(e.data);
      rec.onstop = () => {
        const blob = discardRef.current ? null : new Blob(chunksRef.current, { type: rec.mimeType || 'audio/webm' });
        cleanup();
        setState('idle');
        resolveRef.current?.(blob);
        resolveRef.current = null;
      };
      rec.start(250);
      const began = performance.now();
      setElapsed(0);
      timerRef.current = window.setInterval(() => {
        const secs = (performance.now() - began) / 1000;
        setElapsed(secs);
        if (secs >= MAX_SECONDS) rec.state === 'recording' && rec.stop();
      }, 200);
      setState('recording');
    } catch (err) {
      cleanup();
      const denied = err instanceof DOMException && (err.name === 'NotAllowedError' || err.name === 'SecurityError');
      setError(denied
        ? 'Microphone access is blocked. Allow it in the browser’s site settings, then try again.'
        : 'No microphone was found or it is in use by another app.');
      setState('error');
    }
  }, [state, cleanup]);

  /** Stop and return the recording (null if nothing was captured). */
  const stop = useCallback((): Promise<Blob | null> => {
    const rec = recRef.current;
    if (!rec || rec.state !== 'recording') return Promise.resolve(null);
    return new Promise((resolve) => {
      resolveRef.current = resolve;
      rec.stop();
    });
  }, []);

  const cancel = useCallback(() => {
    discardRef.current = true;
    const rec = recRef.current;
    if (rec && rec.state === 'recording') rec.stop();
    else {
      cleanup();
      setState('idle');
    }
  }, [cleanup]);

  useEffect(() => () => {
    discardRef.current = true;
    if (recRef.current?.state === 'recording') recRef.current.stop();
    cleanup();
  }, [cleanup]);

  return { state, elapsed, error, analyserRef, start, stop, cancel, clearError: () => setError(null), maxSeconds: MAX_SECONDS };
}
