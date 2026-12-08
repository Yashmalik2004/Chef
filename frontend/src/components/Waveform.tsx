import { useEffect, useRef, type RefObject } from 'react';

interface Props {
  analyserRef: RefObject<AnalyserNode | null>;
  active: boolean;
  color?: string;
  bars?: number;
  className?: string;
}

/** Live frequency bars drawn from a Web Audio analyser. */
export default function Waveform({ analyserRef, active, color = '#3be8ff', bars = 48, className = '' }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    let raf = 0;
    const data = new Uint8Array(512);
    const heights = new Float32Array(bars);

    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth, h = canvas.clientHeight;
      if (canvas.width !== w * dpr) { canvas.width = w * dpr; canvas.height = h * dpr; }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const analyser = analyserRef.current;
      if (analyser && active) analyser.getByteFrequencyData(data);
      else data.fill(0);

      // Fit the bar count to the available width so bars never collapse.
      const gap = 3;
      const count = Math.max(4, Math.min(bars, Math.floor((w + gap) / 6)));
      const bw = Math.max(1, (w - gap * (count - 1)) / count);
      const grad = ctx.createLinearGradient(0, 0, w, 0);
      grad.addColorStop(0, '#9b6bff');
      grad.addColorStop(0.5, color);
      grad.addColorStop(1, '#4c7dff');
      ctx.fillStyle = grad;
      for (let i = 0; i < count; i++) {
        // Mirror around the centre so speech energy (low bins) sits in the middle.
        const mid = (count - 1) / 2;
        const bin = Math.floor((Math.abs(i - mid) / mid) * 90) + 2;
        const target = (data[bin] / 255) * h * 0.9;
        heights[i] += (Math.max(target, 2) - heights[i]) * 0.35;
        const bh = heights[i];
        const x = i * (bw + gap);
        const r = Math.max(0, Math.min(bw / 2, bh / 2, 3));
        ctx.beginPath();
        ctx.roundRect(x, (h - bh) / 2, bw, bh, r);
        ctx.fill();
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [analyserRef, active, color, bars]);

  return <canvas ref={canvasRef} className={`h-full w-full ${className}`} aria-hidden />;
}
