import { useEffect, useMemo, useRef, useState } from "react";
import { cn, fmtCell, fmtMonth, fmtNumber, monthZero } from "@/lib/format";

export interface Series {
  name: string;
  values: (number | null)[];
  dashed?: boolean;
}

const SLOTS = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)", "var(--chart-6)", "var(--chart-7)", "var(--chart-8)"];
export const slot = (index: number) => SLOTS[index % SLOTS.length];

function ticks(low: number, high: number, count = 5): number[] {
  if (low === high) return [low];
  const span = high - low;
  const raw = span / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((m) => span / m <= count) ?? raw;
  const first = Math.ceil(low / step) * step;
  const out = [];
  for (let value = first; value <= high + step * 1e-9; value += step) out.push(Math.abs(value) < step * 1e-9 ? 0 : value);
  return out;
}

/** Axis labels share one unit and one number of decimals, so that they compare at a glance. */
export function axisLabels(values: number[]): string[] {
  const most = Math.max(0, ...values.map(Math.abs));
  const [unit, suffix] = most >= 1e9 ? [1e9, "bn"] : most >= 1e6 ? [1e6, "m"] : most >= 1e4 ? [1e3, "k"] : [1, ""];
  const digits = [0, 1, 2, 3, 4, 5, 6].find((d) => values.every((v) => Math.abs(v / unit - Number((v / unit).toFixed(d))) < (most / unit) * 1e-6)) ?? 6;
  const format = new Intl.NumberFormat("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return values.map((v) => (v === 0 ? "0" : v < 0 ? `(${format.format(-v / unit)}${suffix})` : `${format.format(v / unit)}${suffix}`));
}

/** The drawn width follows the page, so that labels keep their size on a narrow screen. */
function useWidth(fallback: number) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    if (!box.current || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(([entry]) => entry.contentRect.width && setWidth(Math.round(entry.contentRect.width)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  return [box, width] as const;
}

/** Lines over a shared x axis (projection step, year…), with a hover read-out. */
/** With `from`, the valuation date, x counts months after it and the axis shows them as dates. */
export function LineChart({ x, series, height = 260, xLabel = "Month of the projection", from, colors }: { x: (number | string)[]; series: Series[]; height?: number; xLabel?: string; from?: string | null; colors?: string[] }) {
  const box = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [frame, width] = useWidth(900);
  const pad = { left: 72, right: 16, top: 12, bottom: 40 };
  const xs = x.map((value, index) => (typeof value === "number" ? value : index));
  const { low, high } = useMemo(() => {
    let lo = Infinity;
    let hi = -Infinity;
    for (const s of series)
      for (const v of s.values)
        if (v !== null && Number.isFinite(v)) {
          lo = Math.min(lo, v);
          hi = Math.max(hi, v);
        }
    if (!Number.isFinite(lo)) return { low: 0, high: 1 };
    if (lo === hi) return { low: lo - 1, high: hi + 1 };
    const margin = (hi - lo) * 0.06;
    return { low: lo > 0 && lo - margin < 0 ? 0 : lo - margin, high: hi + margin };
  }, [series]);
  const xMin = xs.length ? Math.min(...xs) : 0;
  const xMax = xs.length ? Math.max(...xs) : 1;
  const sx = (v: number) => pad.left + ((v - xMin) / (xMax - xMin || 1)) * (width - pad.left - pad.right);
  const sy = (v: number) => pad.top + (1 - (v - low) / (high - low)) * (height - pad.top - pad.bottom);
  const yTicks = ticks(low, high);
  const yLabels = axisLabels(yTicks);
  // Over more than two years the axis marks Januaries, else months.
  const zero = from && xMax - xMin > 24 ? monthZero(from) : null;
  const most = width < 560 ? 5 : 8;
  const xTicks = zero === null ? ticks(xMin, xMax, most).filter((v) => Number.isInteger(v)) : ticks((zero + xMin) / 12, (zero + xMax) / 12, most).filter((v) => Number.isInteger(v)).map((year) => year * 12 - zero);
  const xText = (v: number) => (zero !== null ? (zero + v) / 12 : from ? fmtMonth(from, v) : v);

  const paths = series.map((s) => {
    let d = "";
    let pen = false;
    s.values.forEach((v, i) => {
      if (v === null || !Number.isFinite(v)) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${sx(xs[i]).toFixed(1)},${sy(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  });

  const onMove = (event: React.MouseEvent) => {
    const rect = box.current?.getBoundingClientRect();
    if (!rect || !xs.length) return;
    const px = ((event.clientX - rect.left) / rect.width) * width;
    const value = xMin + ((px - pad.left) / (width - pad.left - pad.right)) * (xMax - xMin);
    let best = 0;
    xs.forEach((v, i) => {
      if (Math.abs(v - value) < Math.abs(xs[best] - value)) best = i;
    });
    setHover(best);
  };

  return (
    <div ref={frame} className="relative">
      <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1">
        {series.map((s, i) => (
          <span key={s.name} className="type-small inline-flex items-center gap-1.5 text-text-2">
            <svg width="18" height="4" aria-hidden="true">
              <line x1="0" x2="18" y1="2" y2="2" stroke={colors?.[i] ?? slot(i)} strokeWidth="2.5" strokeDasharray={s.dashed ? "5 3" : undefined} />
            </svg>
            {s.name}
          </span>
        ))}
      </div>
      <svg ref={box} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" onMouseMove={onMove} onMouseLeave={() => setHover(null)} role="img" aria-label={`${series.map((s) => s.name).join(", ")} by ${xLabel.toLowerCase()}`}>
        {yTicks.map((t, i) => (
          <g key={t}>
            <line x1={pad.left} x2={width - pad.right} y1={sy(t)} y2={sy(t)} stroke={t === 0 ? "var(--border-strong)" : "var(--grid)"} />
            <text x={pad.left - 8} y={sy(t) + 4} textAnchor="end" fontSize="11.5" fill="var(--text-2)">
              {yLabels[i]}
            </text>
          </g>
        ))}
        {xTicks.map((t) => (
          <text key={t} x={sx(t)} y={height - pad.bottom + 18} textAnchor="middle" fontSize="11.5" fill="var(--text-2)">
            {xText(t)}
          </text>
        ))}
        <text x={(pad.left + width - pad.right) / 2} y={height - 4} textAnchor="middle" fontSize="11.5" fill="var(--text-2)">
          {zero !== null ? "Year" : from ? "Month" : xLabel}
        </text>
        {paths.map((d, i) => (
          <path key={series[i].name} d={d} fill="none" stroke={colors?.[i] ?? slot(i)} strokeWidth={2} strokeLinejoin="round" strokeDasharray={series[i].dashed ? "5 4" : undefined} />
        ))}
        {hover !== null && <line x1={sx(xs[hover])} x2={sx(xs[hover])} y1={pad.top} y2={height - pad.bottom} stroke="var(--border-strong)" strokeDasharray="3 3" />}
        {hover !== null &&
          series.map((s, i) => {
            const v = s.values[hover];
            return v === null || v === undefined || !Number.isFinite(v) ? null : <circle key={s.name} cx={sx(xs[hover])} cy={sy(v)} r="3.5" fill={colors?.[i] ?? slot(i)} stroke="var(--surface)" strokeWidth="1.5" />;
          })}
      </svg>
      {hover !== null && (
        <div className={cn("type-small pointer-events-none absolute top-9 max-w-[60%] rounded-md border border-border bg-surface/95 px-3 py-2 shadow-[var(--shadow-2)]", sx(xs[hover]) > width / 2 ? "left-20" : "right-4")}>
          <div className="type-caption mb-1 text-text-2">
            {from ? `${fmtMonth(from, xs[hover])}, month ${x[hover]}` : `${xLabel} ${x[hover]}`}
          </div>
          {series.map((s, i) => (
            <div key={s.name} className="flex items-center gap-2">
              <span className="size-2 shrink-0 rounded-full" style={{ background: colors?.[i] ?? slot(i) }} />
              <span className="min-w-0 flex-1 truncate text-text-2">{s.name}</span>
              <span className="font-medium tabular-nums">{fmtCell(s.values[hover])}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Horizontal bars with signed values (impacts, differences). */
export function Bars({ items, format = fmtNumber }: { items: { label: string; value: number | null }[]; format?: (v: number) => string }) {
  const max = Math.max(1e-12, ...items.map((i) => Math.abs(i.value ?? 0)));
  return (
    <div className="flex flex-col gap-1.5">
      {items.map((item) => {
        const value = item.value ?? 0;
        const share = (Math.abs(value) / max) * 50;
        return (
          <div key={item.label} className="type-small grid grid-cols-[minmax(0,11rem)_1fr_6rem] items-center gap-3">
            <span className="truncate text-text-2" title={item.label}>
              {item.label}
            </span>
            <div className="relative h-4 rounded bg-surface-2">
              <div className="absolute inset-y-0 left-1/2 w-px bg-border-strong" />
              <div className={value >= 0 ? "absolute inset-y-0.5 rounded bg-[var(--chart-1)]" : "absolute inset-y-0.5 rounded bg-[var(--chart-8)]"} style={value >= 0 ? { left: "50%", width: `${share}%` } : { right: "50%", width: `${share}%` }} />
            </div>
            <span className="text-right font-medium tabular-nums">{fmtCell(item.value, format)}</span>
          </div>
        );
      })}
    </div>
  );
}
