import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, type CSSProperties } from "react";
import { request, useCapabilities, useCatalog } from "@/api/client";
import type { Headline, RunDetail } from "@/api/types";
import { Button, Chip, Skeleton } from "@/components/ui";
import { useReview } from "@/features/RunReview";
import { takeCases } from "@/lib/capabilities";
import { cn, exact, fmtCell, fmtCompact } from "@/lib/format";
import { columnLabel, productLabel } from "@/lib/labels";
import { move, MOVES, together } from "@/lib/questions";
import { leadMeasure } from "@/lib/reporting";
import { useQuickRun } from "@/store/quickRun";
import { useStudio } from "@/store/studio";

/** The sliders this result can have: none for a run that takes no changed case beside its base. */
export function useSliders({ run, headline }: RunDetail): typeof MOVES {
  const catalog = useCatalog().data;
  const known = useCapabilities().data?.capabilities;
  if (!catalog || !known || run.run_type !== "Valuation" || run.status !== "completed" || headline.some((h) => h.scenarios > 1)) return [];
  if (takeCases(known, run.products).length < run.products.length) return [];
  return MOVES.filter(([risk]) => run.products.every((code) => catalog[code]?.supported_shocks.includes(risk)));
}

const short = (value: number) => (Math.abs(value) >= 1e4 ? fmtCompact(value) : fmtCell(value));

/** How far a figure moves, in words: a share of it, or the amount where it starts at nothing. */
function effect(from: number, to: number): string {
  const by = Math.abs(to - from);
  const share = from ? `${((by / Math.abs(from)) * 100).toFixed(1)}%` : short(by);
  return !by ? "No change" : share === "0.0%" ? "Almost no change" : `${share} ${to > from ? "higher" : "lower"}`;
}

/** Deaths, lapses, interest and expenses to move on a result. A small part of its policies is
 * valued again for every move; the whole book is one press away. */
export function Try({ detail, sliders }: { detail: RunDetail; sliders: typeof MOVES }) {
  const { run } = detail;
  const id = useId();
  const quick = useQuickRun();
  const client = useQueryClient();
  const setOpenRun = useStudio((s) => s.setOpenRun);
  const review = useReview((s) => s.show);
  const [at, setAt] = useState<Record<string, number>>({});
  const [still, setStill] = useState(at);
  useEffect(() => {
    const pause = setTimeout(() => setStill(at), 200);
    return () => clearTimeout(pause);
  }, [at]);
  const change = together(at);
  const asked = together(still);
  const found = useQuery({
    queryKey: ["estimate", run.id, asked?.case],
    queryFn: () => request<{ headline: Headline[]; policies: Record<string, [number, number]> }>(`/api/runs/${run.id}/estimate`, { method: "POST", body: JSON.stringify({ case: asked!.case }) }),
    enabled: !!asked,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
    retry: false,
  });
  const press = async () => {
    const outcome = await quick.start(run.workspace, run.run_file, change!.label, { label: change!.label, settings: { Cases: [change!.case] }, from: detail.setup });
    if (outcome?.is === "review") review();
    if (outcome?.is !== "started") return;
    void client.invalidateQueries({ queryKey: ["runs"] });
    setOpenRun(outcome.run);
  };
  const lines = run.products.flatMap((product) => {
    const mine = found.data?.headline.filter((h) => h.product === product) ?? [];
    const base = mine.find((h) => h.case === "Base");
    const lead = base && leadMeasure(Object.keys(base.values));
    const [from, to] = [base, mine.find((h) => h !== base)].map((h) => (lead ? h?.values[lead] : undefined));
    return lead && typeof from === "number" && typeof to === "number" ? [{ product, lead, from, to, of: found.data!.policies[product] }] : [];
  });
  const waiting = found.isFetching || at !== still;
  return (
    <div className="@container">
      <h3 className="type-subhead">Try a change</h3>
      <div className="mt-2.5 grid grid-cols-2 gap-x-6 gap-y-2 @2xl:grid-cols-4">
        {sliders.map(([risk, most, step]) => {
          const by = at[risk] ?? 0;
          const { name, text, figure } = move(risk, by);
          return (
            <div key={risk} className="min-w-0">
              <div className="flex items-baseline justify-between gap-2">
                <label htmlFor={id + risk} className="type-small text-text-2">{name}</label>
                <span className={cn("type-small tabular-nums", by ? "font-semibold" : "text-text-2")} aria-hidden="true">{figure}</span>
              </div>
              <input id={id + risk} type="range" min={-most} max={most} step={step} value={by} aria-valuetext={text} style={{ "--at": `${50 + (by / most) * 50}%` } as CSSProperties} onChange={(event) => setAt({ ...at, [risk]: Number(event.target.value) })} />
            </div>
          );
        })}
      </div>
      <div className="mt-3 flex min-h-[4.75rem] flex-wrap @2xl:min-h-[3.75rem] items-center gap-x-6 gap-y-3">
        <div className="min-w-[min(100%,15rem)] flex-1" role="status" aria-busy={waiting}>
          {!change ? <p className="type-small text-text-2">Move a slider and the effect shows here at once, estimated from a part of the policies.</p>
            : found.error && !waiting ? <p className="type-small text-neg">{found.error.message}</p>
            : !lines.length ? <><Skeleton className="h-8 w-28" /><p className="type-caption mt-1.5 text-text-2">Working out the first estimate…</p></>
            : lines.map(({ product, lead, from, to, of }) => (
              <div key={product} className={cn("transition-opacity", waiting && "opacity-50")}>
                <p className="flex flex-wrap items-center gap-x-2.5">
                  <span className="type-figure text-[26px] leading-9" title={exact(to - from)}>{effect(from, to)}</span>
                  <Chip tone="warn">Estimate</Chip>
                </p>
                <p className="type-caption text-text-2">{run.products.length > 1 && `${productLabel(product)}: `}{columnLabel(lead)} {short(from)} → {short(to)}, {of[0] < of[1] ? `from ${of[0].toLocaleString("en-GB")} of the ${of[1].toLocaleString("en-GB")} policies, drawn by chance` : `from all ${of[1].toLocaleString("en-GB")} policies`}.</p>
              </div>
            ))}
        </div>
        {change && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" disabled={!!quick.busy} onClick={() => void press()}>{quick.busy === change.label ? "Running…" : "Run the whole book"}</Button>
            <Button size="sm" variant="ghost" onClick={() => setAt({})}>Reset</Button>
          </div>
        )}
      </div>
      {quick.problem && <p role="alert" className="type-small mt-2 text-neg">{quick.problem}</p>}
    </div>
  );
}
