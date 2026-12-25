import { cn, exact, fmtCompact } from "@/lib/format";

export interface MovementBar {
  label: string;
  value: number;
  /** Opens where the amount comes from. */
  why?: () => void;
}

const Amount = ({ bar, children }: { bar: MovementBar; children: string }) => bar.why
  ? <button type="button" aria-haspopup="dialog" aria-label={`Why: ${bar.label}, ${children}`} onClick={bar.why} className="cursor-pointer decoration-dotted underline-offset-4 hover:underline focus-visible:underline">{children}</button>
  : <>{children}</>;

/** Up and down keep the two colours that charts use for a rise and a fall; the sign is in the
 * figure as well, so the colour is never the only sign of it. */
const fill = (value: number) => (value >= 0 ? "bg-[var(--chart-1)]" : "bg-[var(--chart-8)]");
const signed = (value: number) => (value > 0 ? `+${fmtCompact(value)}` : fmtCompact(value));
const row = "grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)_5rem] items-center gap-3";

/** From one total to the next: each bar starts where the one before ended. The bars share the
 * scale of the movement, not of the totals, which stand above and below as figures. */
export function Waterfall({ start, end, bars }: { start?: MovementBar | null; end?: MovementBar | null; bars: MovementBar[] }) {
  // What the bars leave unexplained is shown rather than hidden in the last total.
  const gap = start && end ? end.value - start.value - bars.reduce((sum, b) => sum + b.value, 0) : 0;
  const size = Math.max(...bars.map((b) => Math.abs(b.value)), Math.abs((end?.value ?? 0) - (start?.value ?? 0)), 1e-12);
  const all = Math.abs(gap) > size * 1e-6 ? [...bars, { label: "Not explained", value: gap }] : bars;
  let at = 0;
  const steps = all.map((b) => {
    const from = at;
    at += b.value;
    return { ...b, from, to: at };
  });
  const low = Math.min(0, ...steps.map((s) => s.to));
  const span = Math.max(0, ...steps.map((s) => s.to)) - low || 1;
  const x = (value: number) => ((value - low) / span) * 100;
  const total = (bar: MovementBar) => (
    <li className="flex items-baseline justify-between gap-3 py-1.5 font-semibold">
      <span className="min-w-0">{bar.label}</span>
      <span className="type-figure text-[17px]" title={exact(bar.value)}><Amount bar={bar}>{bar.value ? fmtCompact(bar.value) : "–"}</Amount></span>
    </li>
  );
  return (
    <ol className="type-small">
      {start && total(start)}
      {steps.map((s, i) => (
        <li key={i} className={cn(row, "py-0.5")} title={`${s.label}: ${exact(s.value)}`}>
          <span className="text-text-2">{s.label}</span>
          <span className="relative h-5" aria-hidden="true">
            <span className={cn("absolute inset-y-[3px] min-w-[2px] rounded-[3px]", fill(s.value))} style={{ left: `${x(Math.min(s.from, s.to))}%`, width: `${(Math.abs(s.value) / span) * 100}%` }} />
            {i < steps.length - 1 && <span className="absolute top-[17px] h-[10px] w-px bg-border-strong" style={{ left: `${x(s.to)}%` }} />}
          </span>
          <span className="text-right font-medium tabular-nums"><Amount bar={s}>{signed(s.value)}</Amount></span>
        </li>
      ))}
      {end && total(end)}
    </ol>
  );
}

/** Effects around zero, the largest first. */
export function Effects({ bars }: { bars: MovementBar[] }) {
  const most = Math.max(...bars.map((b) => Math.abs(b.value)), 1e-12);
  const falls = bars.some((b) => b.value < 0);
  const rises = bars.some((b) => b.value > 0);
  // With effects on one side only, the whole width shows them.
  const zero = falls && rises ? 50 : falls ? 100 : 0;
  const width = falls && rises ? 50 : 100;
  return (
    <ol className="type-small">
      {[...bars].sort((a, b) => Math.abs(b.value) - Math.abs(a.value)).map((b, i) => {
        const share = (Math.abs(b.value) / most) * width;
        return (
          <li key={i} className={cn(row, "py-0.5")} title={`${b.label}: ${exact(b.value)}`}>
            <span className="text-text-2">{b.label}</span>
            <span className="relative h-5" aria-hidden="true">
              <span className="absolute -inset-y-0.5 w-px bg-border-strong" style={{ left: `${zero}%` }} />
              <span className={cn("absolute inset-y-[3px]", b.value >= 0 ? "rounded-r-[3px]" : "rounded-l-[3px]", fill(b.value))} style={{ left: `${b.value >= 0 ? zero : zero - share}%`, width: `${share}%` }} />
            </span>
            <span className="text-right font-medium tabular-nums"><Amount bar={b}>{signed(b.value)}</Amount></span>
          </li>
        );
      })}
    </ol>
  );
}
