import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';

/** Plays OpenAI text-to-speech audio and exposes an analyser for the visuals. */
export function useSpeaker() {
  const [speaking, setSpeaking] = useState(false);
  const [loading, setLoading] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const urlRef = useRef<string | null>(null);
  const tokenRef = useRef(0);

  const stop = useCallback(() => {
    tokenRef.current++;
    audioRef.current?.pause();
    audioRef.current = null;
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = null;
    setSpeaking(false);
    setLoading(false);
  }, []);

  const speak = useCallback(async (text: string, voice?: string) => {
    stop();
    const token = ++tokenRef.current;
    setLoading(true);
    try {
      const blob = await api.speak(text, voice);
      if (token !== tokenRef.current) return;
      const url = URL.createObjectURL(blob);
      urlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      try {
        ctxRef.current ??= new AudioContext();
        const analyser = ctxRef.current.createAnalyser();
        analyser.fftSize = 512;
        ctxRef.current.createMediaElementSource(audio).connect(analyser);
        analyser.connect(ctxRef.current.destination);
        analyserRef.current = analyser;
      } catch {
        analyserRef.current = null; // visuals degrade gracefully; audio still plays
      }
      audio.onended = () => token === tokenRef.current && stop();
      setLoading(false);
      setSpeaking(true);
      await audio.play();
    } catch (err) {
      if (token === tokenRef.current) stop();
      throw err;
    }
  }, [stop]);

  useEffect(() => () => {
    stop();
    ctxRef.current?.close().catch(() => undefined);
  }, [stop]);

  return { speaking, loading, speak, stop, analyserRef };
}
