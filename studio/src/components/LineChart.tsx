import { useMemo, useRef, useState } from "react";
import { fmtCompact, fmtNumber } from "@/lib/format";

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

/** Lines over a shared x axis (projection step, year…), with a hover read-out. */
export function LineChart({ x, series, height = 260, xLabel = "Projection step", colors }: { x: (number | string)[]; series: Series[]; height?: number; xLabel?: string; colors?: string[] }) {
  const box = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const width = 900;
  const pad = { left: 64, right: 16, top: 12, bottom: 34 };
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
  const xTicks = ticks(xMin, xMax, 8).filter((v) => Number.isInteger(v));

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
    <div className="relative">
      <svg ref={box} viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" onMouseMove={onMove} onMouseLeave={() => setHover(null)} role="img">
        {yTicks.map((t) => (
          <g key={t}>
            <line x1={pad.left} x2={width - pad.right} y1={sy(t)} y2={sy(t)} stroke={t === 0 ? "var(--border-strong)" : "var(--grid)"} />
            <text x={pad.left - 8} y={sy(t) + 4} textAnchor="end" fontSize="11" fill="var(--text-3)">
              {fmtCompact(t)}
            </text>
          </g>
        ))}
        {xTicks.map((t) => (
          <text key={t} x={sx(t)} y={height - pad.bottom + 16} textAnchor="middle" fontSize="11" fill="var(--text-3)">
            {t}
          </text>
        ))}
        <text x={(pad.left + width - pad.right) / 2} y={height - 4} textAnchor="middle" fontSize="11" fill="var(--text-3)">
          {xLabel}
        </text>
        {paths.map((d, i) => (
          <path key={series[i].name} d={d} fill="none" stroke={colors?.[i] ?? slot(i)} strokeWidth={1.8} strokeDasharray={series[i].dashed ? "5 4" : undefined} />
        ))}
        {hover !== null && <line x1={sx(xs[hover])} x2={sx(xs[hover])} y1={pad.top} y2={height - pad.bottom} stroke="var(--border-strong)" strokeDasharray="3 3" />}
      </svg>
      {hover !== null && (
        <div className="type-small pointer-events-none absolute top-2 right-2 max-w-[60%] rounded-md border border-border bg-surface/95 px-3 py-2 shadow-[var(--shadow-2)]">
          <div className="type-caption mb-1 text-text-2">
            {xLabel} {x[hover]}
          </div>
          {series.map((s, i) => (
            <div key={s.name} className="flex items-center gap-2">
              <span className="size-2 shrink-0 rounded-full" style={{ background: colors?.[i] ?? slot(i) }} />
              <span className="min-w-0 flex-1 truncate text-text-2">{s.name}</span>
              <span className="font-medium">{fmtNumber(s.values[hover])}</span>
            </div>
          ))}
        </div>
      )}
      <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
        {series.map((s, i) => (
          <span key={s.name} className="type-caption inline-flex items-center gap-1.5 font-normal text-text-2">
            <span className="h-0.5 w-4 rounded" style={{ background: colors?.[i] ?? slot(i) }} />
            {s.name}
          </span>
        ))}
      </div>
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
          <div key={item.label} className="type-small grid grid-cols-[minmax(0,14rem)_1fr_7rem] items-center gap-3">
            <span className="truncate text-text-2" title={item.label}>
              {item.label}
            </span>
            <div className="relative h-4 rounded bg-surface-2">
              <div className="absolute inset-y-0 left-1/2 w-px bg-border-strong" />
              <div className={value >= 0 ? "absolute inset-y-0.5 rounded bg-[var(--chart-1)]" : "absolute inset-y-0.5 rounded bg-[var(--chart-8)]"} style={value >= 0 ? { left: "50%", width: `${share}%` } : { right: "50%", width: `${share}%` }} />
            </div>
            <span className="text-right font-medium">{item.value === null ? "–" : format(value)}</span>
          </div>
        );
      })}
    </div>
  );
}
