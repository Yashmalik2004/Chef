import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';

/**
 * Chart primitives for the admin dashboard.
 * Palette validated (dataviz validator, dark mode, surface #0a0f1c): slots below pass
 * lightness band, chroma floor, CVD (worst adjacent ΔE 12.8) and 3:1 contrast.
 * Status hues are reserved for run outcomes and always ship with a legend label.
 */
export const SERIES = ['#338ced', '#e76624', '#00a888'] as const;
export const STATUS_HUES = { good: '#0aac23', warning: '#fbb315', critical: '#dc3c3d', neutral: '#6b7894' } as const;

const INK = { primary: '#e6f0ff', secondary: '#8fa0c2', grid: 'rgba(140,170,255,0.10)', axis: 'rgba(140,170,255,0.28)', surface: '#0a0f1c' };

export interface Series { key: string; label: string; color: string }
export type Row = { bucket: string };
const val = (d: Row, key: string) => Number((d as unknown as Record<string, unknown>)[key] ?? 0);

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T | null>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(260, Math.floor(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

function niceMax(v: number): number {
  if (v <= 0) return 4;
  const exp = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / exp;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10;
  return Math.max(4, step * exp);
}

const tick = (n: number) => (n >= 10_000 ? Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(n) : n.toLocaleString());

export function bucketLabel(iso: string, grain: string, long = false): string {
  const d = new Date(`${iso}T00:00:00Z`);
  const opts: Intl.DateTimeFormatOptions = grain === 'month'
    ? { month: 'short', year: long ? 'numeric' : '2-digit', timeZone: 'UTC' }
    : { month: 'short', day: 'numeric', timeZone: 'UTC', ...(long ? { year: 'numeric' } : {}) };
  const s = d.toLocaleDateString(undefined, opts);
  return grain === 'week' && long ? `Week of ${s}` : s;
}

export function Legend({ series, shape = 'rect' }: { series: Series[]; shape?: 'rect' | 'line' }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-haze" aria-label="Legend">
      {series.map((s) => (
        <li key={s.key} className="flex items-center gap-1.5">
          <span aria-hidden className={shape === 'line' ? 'h-0.5 w-3.5 rounded-full' : 'h-2.5 w-2.5 rounded-[3px]'} style={{ background: s.color }} />
          {s.label}
        </li>
      ))}
    </ul>
  );
}

interface TimeChartProps {
  data: Row[];
  series: Series[];
  grain: string;
  kind: 'line' | 'stacked';
  height?: number;
  title: string;
  /** Optional value formatter for tooltip/table. */
  format?: (n: number) => string;
  footer?: ReactNode;
  fade?: boolean;
}

/** Time series as a line (one or more series) or stacked columns, with hover tooltip and table view. */
export function TimeChart({ data, series, grain, kind, height = 240, title, format = (n) => n.toLocaleString(), footer, fade }: TimeChartProps) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const clipId = useId();
  const m = { top: 12, right: 12, bottom: 26, left: 44 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;
  const n = data.length;

  const totals = useMemo(() => data.map((d) => series.reduce((a, s) => a + val(d, s.key), 0)), [data, series]);
  const max = niceMax(kind === 'stacked' ? Math.max(0, ...totals) : Math.max(0, ...data.flatMap((d) => series.map((s) => val(d, s.key)))));
  const y = (v: number) => m.top + ih - (v / max) * ih;
  const band = n ? iw / n : iw;
  const xCenter = (i: number) => m.left + band * i + band / 2;
  const xLine = (i: number) => (n <= 1 ? m.left + iw / 2 : m.left + (iw * i) / (n - 1));
  const x = kind === 'stacked' ? xCenter : xLine;
  const barW = Math.max(2, Math.min(24, band - 2));
  const ticks = [0, max / 4, max / 2, (3 * max) / 4, max];
  const labelEvery = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / 72))));

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const i = kind === 'stacked' ? Math.floor(px / band) : Math.round((px / iw) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  };

  const hoverRow = hover !== null ? data[hover] : null;
  const tooltipLeft = hover !== null ? Math.max(0, Math.min(x(hover) + 12, width - 190)) : 0;

  return (
    <figure className={`min-w-0 transition-opacity ${fade ? 'opacity-50' : ''}`}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <figcaption className="text-sm font-medium text-signal">{title}</figcaption>
        <div className="flex items-center gap-4">
          {series.length >= 2 && <Legend series={series} shape={kind === 'line' ? 'line' : 'rect'} />}
          <button onClick={() => setTable((t) => !t)} className="text-xs text-haze underline-offset-2 hover:text-signal hover:underline" aria-pressed={table}>
            {table ? 'Show chart' : 'Show table'}
          </button>
        </div>
      </div>
      {table ? (
        <div className="max-h-[320px] overflow-auto rounded-xl border border-line">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-abyss text-left text-xs text-haze">
              <tr><th className="px-3 py-2 font-medium">Period</th>{series.map((s) => <th key={s.key} className="px-3 py-2 text-right font-medium">{s.label}</th>)}</tr>
            </thead>
            <tbody className="tabular-nums">
              {data.map((d) => (
                <tr key={d.bucket} className="border-t border-line">
                  <td className="px-3 py-1.5 text-haze">{bucketLabel(d.bucket, grain, true)}</td>
                  {series.map((s) => <td key={s.key} className="px-3 py-1.5 text-right text-signal">{format(val(d, s.key))}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div ref={ref} className="relative w-full min-w-0 overflow-hidden">
          <svg width={width} height={height} role="img" aria-label={`${title}. Use “Show table” for the values.`} className="block">
            <defs><clipPath id={clipId}><rect x={m.left} y={m.top - 4} width={iw} height={ih + 4} /></clipPath></defs>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={m.left} x2={m.left + iw} y1={y(t)} y2={y(t)} stroke={t === 0 ? INK.axis : INK.grid} strokeWidth={1} />
                <text x={m.left - 8} y={y(t)} dy="0.32em" textAnchor="end" fontSize={11} fill={INK.secondary} className="tabular-nums">{tick(Math.round(t))}</text>
              </g>
            ))}
            {data.map((d, i) => (i % labelEvery === 0 || i === n - 1) && (
              <text key={d.bucket} x={x(i)} y={height - 8} textAnchor={i === n - 1 && n > 1 ? 'end' : i === 0 && kind === 'line' ? 'start' : 'middle'} fontSize={11} fill={INK.secondary}>
                {(i === n - 1 || i % labelEvery === 0) ? bucketLabel(d.bucket, grain) : ''}
              </text>
            ))}

            {kind === 'stacked' ? data.map((d, i) => {
              let acc = 0;
              const parts = series.map((s) => ({ s, v: val(d, s.key) })).filter((p) => p.v > 0);
              return (
                <g key={d.bucket} opacity={hover === null || hover === i ? 1 : 0.55}>
                  {parts.map((p, j) => {
                    const y0 = y(acc);
                    acc += p.v;
                    const y1 = y(acc);
                    const top = j === parts.length - 1;
                    const h = Math.max(0, y0 - y1 - (j > 0 ? 2 : 0)); // 2px surface gap between segments
                    const r = top ? Math.min(4, h, barW / 2) : 0;
                    const bx = x(i) - barW / 2;
                    const by = y1;
                    return top && r > 0
                      ? <path key={p.s.key} fill={p.s.color} d={`M${bx},${by + h} V${by + r} Q${bx},${by} ${bx + r},${by} H${bx + barW - r} Q${bx + barW},${by} ${bx + barW},${by + r} V${by + h} Z`} />
                      : <rect key={p.s.key} x={bx} y={by} width={barW} height={h} fill={p.s.color} />;
                  })}
                </g>
              );
            }) : (
              <g clipPath={`url(#${clipId})`}>
                {series.map((s) => {
                  const pts = data.map((d, i) => `${x(i)},${y(val(d, s.key))}`);
                  return (
                    <g key={s.key}>
                      {series.length === 1 && <path d={`M${x(0)},${y(0)} L${pts.join(' L')} L${x(n - 1)},${y(0)} Z`} fill={s.color} opacity={0.1} />}
                      <polyline points={pts.join(' ')} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                    </g>
                  );
                })}
              </g>
            )}

            {hover !== null && kind === 'line' && (
              <g>
                <line x1={x(hover)} x2={x(hover)} y1={m.top} y2={m.top + ih} stroke={INK.axis} strokeWidth={1} />
                {series.map((s) => (
                  <circle key={s.key} cx={x(hover)} cy={y(val(data[hover], s.key))} r={4.5} fill={s.color} stroke={INK.surface} strokeWidth={2} />
                ))}
              </g>
            )}
            <rect x={m.left} y={m.top} width={iw} height={ih} fill="transparent" onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
          </svg>
          {hoverRow && (
            <div className="pointer-events-none absolute top-2 z-10 w-[min(178px,100%)] rounded-xl border border-line bg-abyss/95 px-3 py-2 shadow-xl backdrop-blur" style={{ left: tooltipLeft }}>
              <p className="text-xs text-haze">{bucketLabel(hoverRow.bucket, grain, true)}</p>
              <ul className="mt-1 space-y-0.5">
                {series.map((s) => (
                  <li key={s.key} className="flex items-center gap-2 text-xs">
                    <span aria-hidden className="h-0.5 w-3 rounded-full" style={{ background: s.color }} />
                    <span className="text-haze">{s.label}</span>
                    <span className="ml-auto font-semibold text-signal tabular-nums">{format(val(hoverRow, s.key))}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {footer && <div className="mt-3">{footer}</div>}
    </figure>
  );
}

export function StatTile({ label, value, sub, accent }: { label: string; value: string; sub?: ReactNode; accent?: string }) {
  return (
    <div className="glass relative overflow-hidden rounded-2xl p-4 sm:p-5">
      {accent && <span aria-hidden className="absolute inset-x-0 top-0 h-px" style={{ background: `linear-gradient(90deg, transparent, ${accent}, transparent)` }} />}
      <p className="text-xs text-haze">{label}</p>
      <p className="mt-1.5 text-[26px] leading-none font-semibold tracking-tight text-signal">{value}</p>
      {sub && <div className="mt-2 text-xs text-dim">{sub}</div>}
    </div>
  );
}

/** Thin segmented bar: one whole split into parts, with a legend carrying names and values. */
export function SplitBar({ parts, format = (n: number) => n.toLocaleString() }: { parts: { label: string; value: number; color: string }[]; format?: (n: number) => string }) {
  const total = parts.reduce((a, p) => a + p.value, 0);
  return (
    <div>
      <div className="flex h-2 w-full gap-[2px] overflow-hidden rounded-full bg-white/[0.04]" role="img"
        aria-label={parts.map((p) => `${p.label}: ${format(p.value)}${total ? ` (${Math.round((p.value / total) * 100)}%)` : ''}`).join(', ')}>
        {total > 0 && parts.filter((p) => p.value > 0).map((p) => (
          <span key={p.label} className="h-full first:rounded-l-full last:rounded-r-full" style={{ width: `${(p.value / total) * 100}%`, background: p.color }} />
        ))}
      </div>
      <ul className="mt-3 space-y-1.5">
        {parts.map((p) => (
          <li key={p.label} className="flex items-center gap-2 text-sm">
            <span aria-hidden className="h-2.5 w-2.5 rounded-[3px]" style={{ background: p.color }} />
            <span className="text-haze">{p.label}</span>
            <span className="ml-auto font-medium text-signal tabular-nums">{format(p.value)}</span>
            <span className="w-11 text-right text-xs text-dim tabular-nums">{total ? `${Math.round((p.value / total) * 100)}%` : '—'}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
