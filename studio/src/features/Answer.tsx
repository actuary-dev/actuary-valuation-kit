import { ArrowRight, TrendingDown, TrendingUp } from "lucide-react";
import type { ReactNode } from "react";
import { useAssistantStatus } from "@/api/assistant";
import { useCatalog, useOutput, usePair, useRun, useRuns } from "@/api/client";
import type { Change, Headline, OutputFile, RunDetail, RunMeta } from "@/api/types";
import { Skeleton, Stat } from "@/components/ui";
import { TraceButton } from "@/features/Trace";
import { cn, exact, fmtCell, fmtCompact, fmtPct, fmtTime } from "@/lib/format";
import { caseLabel, columnLabel, productLabel, prose, readable, variableHint } from "@/lib/labels";
import { leadMeasure, statisticLabel } from "@/lib/reporting";
import { navigate } from "@/shell/router";
import { useAssistant } from "@/store/assistant";
import { useStudio } from "@/store/studio";

const day = (date: string) => {
  const found = new Date(`${date}T00:00:00`);
  return Number.isNaN(found.getTime()) ? date : found.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
};

/** The finished run of the same kind before this one: of the same run file where there is one. */
export function runBefore(run: RunMeta, runs: RunMeta[]): RunMeta | undefined {
  const earlier = runs
    .filter((r) => r.id !== run.id && r.status === "completed" && r.workspace === run.workspace && r.run_type === run.run_type && r.created < run.created)
    .sort((a, b) => b.created.localeCompare(a.created));
  return earlier.find((r) => r.run_file === run.run_file) ?? earlier[0];
}

/** What one run changed that the other did not, in the words of the run's own list of changes. */
export function reasons(now: Change[], before: Change[]): string[] {
  const key = (c: Change) => `${c.kind}/${c.name}`;
  const was = new Map(before.map((c) => [key(c), c]));
  const is = new Set(now.map(key));
  const say = (c: Change) => `${c.kind === "setting" ? readable(c.name) : c.name}: ${c.detail.replace(" -> ", " → ")}`;
  return [
    ...now.filter((c) => was.get(key(c))?.detail !== c.detail).map(say),
    ...before.filter((c) => !is.has(key(c))).map((c) => `${c.name}: back to the run file`),
  ];
}

function Shell({ label, value, note, trace, aside, children }: { label: string; value: number | null; note: string; trace?: (figure: ReactNode) => ReactNode; aside?: ReactNode; children?: ReactNode }) {
  const figure = (
    <span className="block px-1">
      <span className="type-figure block text-[44px] leading-[1.1] tracking-[-0.02em] @3xl/main:text-[56px]" title={exact(value)}>{value !== null && Math.abs(value) >= 1e4 ? fmtCompact(value) : fmtCell(value)}</span>
    </span>
  );
  return (
    <section className="rounded-2xl border border-border bg-surface shadow-[var(--shadow-1)]">
      <div className="grid grid-cols-1 gap-x-8 gap-y-5 p-5 @3xl/main:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] @3xl/main:p-6">
        <div className="min-w-0">
          <h2 className="type-subhead text-text-2">{label}</h2>
          <div className="-ml-1 mt-1 w-fit max-w-full">{trace ? trace(figure) : figure}</div>
          <p className="type-small mt-1.5 text-text-2">{note}</p>
        </div>
        {aside && <div className="min-w-0 @3xl/main:border-l @3xl/main:border-border @3xl/main:pl-8">{aside}</div>}
      </div>
      {children}
    </section>
  );
}

/** One product's answer: the figure asked for, what moved since the run before, then the rest. */
export function Answer({ detail, items }: { detail: RunDetail; items: Headline[] }) {
  const base = items.find((h) => h.case === "Base") ?? items[0];
  const { run } = detail;
  const catalog = useCatalog();
  const runs = useRuns();
  const lead = leadMeasure(Object.keys(base.values));
  const outputs = new Map((catalog.data?.[base.product]?.outputs ?? []).map((o) => [o.name, o]));
  const hint = (name: string) => [columnLabel(name), prose(outputs.get(name)?.definition), variableHint(name)].filter(Boolean).join("\n");
  const target = (measure: string) => ({ run: run.id, product: base.product, case: base.case, paths: base.scenarios, measure, step: base.step });
  const before = runBefore(run, runs.data?.runs ?? []);
  if (!lead) return null;
  const who = run.products.length === 1 && run.policies ? `${run.policies.toLocaleString("en-GB")} ${productLabel(base.product)} policies` : productLabel(base.product);
  const amount = base.values[lead];
  const others = Object.entries(base.values).filter(([name]) => name !== lead);
  const statistic = statisticLabel(base);
  return (
    <Shell
      label={columnLabel(lead)}
      value={amount}
      note={[amount !== null && Math.abs(amount) >= 1e4 && fmtCell(amount), run.currency, `${who} on ${day(run.valuation_date)}`, `projection step ${base.step}`, base.case !== "Base" && caseLabel(base.case), statistic !== "Single path" && statistic].filter(Boolean).join(" · ")}
      trace={(figure) => <TraceButton title={`${hint(lead)}\nPress to see how it is calculated`} target={target(lead)}>{figure}</TraceButton>}
      aside={items.length > 1 ? <CaseEffects base={base} items={items} measure={lead} /> : before ? <Since key={before.id} detail={detail} before={before} now={base} measure={lead} /> : <Next first={runs.isSuccess} />}
    >
      {others.length > 0 && (
        <div className="border-t border-border px-5 py-4 @3xl/main:px-6">
          <h3 className="type-overline mb-2.5 text-text-2">Also at this step</h3>
          <div className="grid grid-cols-2 gap-2.5 @3xl/main:grid-cols-4">
            {others.map(([name, value]) => {
              const large = value !== null && Math.abs(value) >= 1e4;
              return (
                <TraceButton key={name} title={hint(name)} target={target(name)}>
                  <Stat hint={hint(name)} label={columnLabel(name)} value={large ? fmtCompact(value) : fmtCell(value)} sub={large ? fmtCell(value) : undefined} />
                </TraceButton>
              );
            })}
          </div>
        </div>
      )}
    </Shell>
  );
}

/** What each case of this run does to the figure, the largest effect first. */
function CaseEffects({ base, items, measure }: { base: Headline; items: Headline[]; measure: string }) {
  const from = base.values[measure];
  const setPart = useStudio((s) => s.setPart);
  const moves = items.filter((h) => h !== base).map((h) => ({ name: caseLabel(h.case), to: h.values[measure] }))
    .map((m) => ({ ...m, change: m.to === null || m.to === undefined || from === null ? null : m.to - from }))
    .sort((a, b) => Math.abs(b.change ?? 0) - Math.abs(a.change ?? 0));
  const [first, ...rest] = moves;
  const text = (change: number | null) => (change === null ? "Not available" : change === 0 ? "No change" : `${change > 0 ? "+" : ""}${fmtCompact(change)}`);
  const share = (change: number | null) => (change && from ? fmtPct((change / Math.abs(from)) * 100, 1) : "");
  return (
    <div>
      <p className="type-small text-text-2">With <span className="font-medium text-text">{first.name}</span></p>
      <p className="mt-1 flex flex-wrap items-baseline gap-x-2.5" title={exact(first.change)}>
        <span className="type-figure text-[26px] leading-9">{text(first.change)}</span>
        <span className="font-medium text-text-2">{share(first.change)}</span>
      </p>
      {rest.length > 0 && <dl className="type-small mt-2 space-y-0.5">
        {rest.slice(0, 5).map((m) => <div key={m.name} className="flex justify-between gap-3"><dt className="min-w-0 truncate text-text-2">{m.name}</dt><dd className="shrink-0 tabular-nums" title={exact(m.change)}>{text(m.change)} <span className="text-text-2">{share(m.change)}</span></dd></div>)}
      </dl>}
      <button className="type-small mt-3 inline-flex items-center gap-1 font-medium text-accent-text hover:underline" onClick={() => setPart("policies")}>See which policies drive it <ArrowRight size={14} aria-hidden="true" /></button>
    </div>
  );
}

/** What moved since the run before, and which changes of the setup can explain it. */
function Since({ detail, before, now, measure }: { detail: RunDetail; before: RunMeta; now: Headline; measure: string }) {
  const other = useRun(before.id);
  const pair = usePair(before.id, detail.run.id);
  const { setCompare } = useStudio();
  const compare = () => {
    setCompare([before.id, detail.run.id]);
    navigate("compare");
  };
  const link = <button className="type-small mt-3 inline-flex items-center gap-1 font-medium text-accent-text hover:underline" onClick={compare}>Compare the two runs <ArrowRight size={14} aria-hidden="true" /></button>;
  const title = <p className="type-small text-text-2">Since “<span className="font-medium text-text">{before.label}</span>”, {fmtTime(before.created)}</p>;
  if (!other.data || (!pair.data && !pair.error)) return other.error ? title : <div>{title}<Skeleton className="mt-2 h-8 w-40" /><Skeleton className="mt-3 h-4 w-64" /></div>;
  const was = other.data.headline.find((h) => h.product === now.product && h.case === now.case);
  const same = !!was && !pair.data?.blocked && !!pair.data && was.statistic === now.statistic && was.measure === now.measure && was.step === now.step;
  const a = was?.values[measure];
  const b = now.values[measure];
  if (!same || a === null || a === undefined || b === null)
    return <div>{title}<p className="mt-2">The two runs measure something different here, so no change is shown.</p>{link}</div>;
  const change = b - a;
  const why = reasons(detail.changes, other.data.changes);
  const differs = pair.data!.checks.filter((c) => c.status === "differs").map((c) => c.aspect.replace(/(?<= · )[A-Z][A-Z0-9_]*$/, productLabel));
  const Icon = change > 0 ? TrendingUp : TrendingDown;
  return (
    <div>
      {title}
      {change === 0 ? <p className="type-title mt-1.5">No change</p> : (
        <p className="mt-1 flex flex-wrap items-baseline gap-x-2.5" title={exact(change)}>
          <Icon size={19} className="self-center text-text-2" aria-hidden="true" />
          <span className="type-figure text-[26px] leading-9">{change > 0 ? `+${fmtCompact(change)}` : fmtCompact(change)}</span>
          {a !== 0 && <span className="font-medium text-text-2">{fmtPct((change / Math.abs(a)) * 100, 1)}</span>}
        </p>
      )}
      <div className="type-small mt-2">
        {why.length ? (
          <>
            <p className="font-medium">What was changed</p>
            <ul className="mt-0.5 space-y-0.5 text-text-2">
              {why.slice(0, 3).map((line) => <li key={line} className="truncate" title={line}>{line}</li>)}
              {why.length > 3 && <li>and {why.length - 3} more</li>}
            </ul>
          </>
        ) : <p className="text-text-2">{differs.length ? `The edits are the same. What differs: ${differs.slice(0, 4).map((d) => d.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase())).join(", ")}.` : "Nothing in the setup was changed between them."}</p>}
      </div>
      {link}
    </div>
  );
}

/** With nothing to compare yet, the step that makes a comparison. */
function Next({ first }: { first: boolean }) {
  const status = useAssistantStatus();
  const assistant = useAssistant();
  const ask = (text: string) => {
    assistant.show();
    void assistant.ask(text);
  };
  if (!first) return <Skeleton className="h-20" />;
  return (
    <div>
      <p className="type-subhead">See what moves it</p>
      <p className="type-small mt-0.5 text-text-2">This is the first run of its kind here. Change one thing and run again: the difference is then shown in this place.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {status?.available
          ? ["What if 10% more policyholders lapse?", "What if deaths are 15% higher?", "Explain this result"].map((text) => <button key={text} onClick={() => ask(text)} className={idea}>{text}</button>)
          : <><button className={idea} onClick={() => navigate("assumptions")}>Change an assumption</button><button className={idea} onClick={() => navigate("setup")}>Change the run setup</button></>}
      </div>
    </div>
  );
}
const idea = "type-small rounded-2xl border border-border bg-surface px-3 py-1.5 font-medium text-accent-text hover:border-accent/60 hover:bg-accent-soft";

/** The answer of an IFRS 17 run: the service margin over every contract group. */
export function Ifrs17Answer({ detail, file }: { detail: RunDetail; file: OutputFile }) {
  const table = useOutput(detail.run.id, file.path, { offset: 0, limit: 10 });
  const totals = table.data?.totals;
  const names = Object.keys(totals ?? {});
  const lead = [/CSM.*CLOSING|CLOSING.*CSM/, /^CSM_AT_RECOGNITION$/, /^CSM/].map((find) => names.find((n) => find.test(n))).find(Boolean);
  if (!table.data) return table.error ? null : <Skeleton className="h-44 rounded-2xl" />;
  if (!lead || totals![lead].value === null || totals![lead].missing) return null;
  const beside = names.filter((n) => n !== lead && /LOSS_COMPONENT|^BEL_CURRENT$|^RA_CURRENT$|CLOSING/.test(n) && totals![n].value !== null && !totals![n].missing).slice(0, 4);
  return (
    <Shell
      label={columnLabel(lead)}
      value={totals![lead].value}
      note={[Math.abs(totals![lead].value!) >= 1e4 && fmtCell(totals![lead].value), detail.run.currency, `all ${table.data.total.toLocaleString("en-GB")} contract groups on ${day(detail.run.valuation_date)}`].filter(Boolean).join(" · ")}
      aside={beside.length > 0 && (
        <dl className={cn("grid gap-x-6 gap-y-3", beside.length > 1 && "grid-cols-2")}>
          {beside.map((n) => (
            <div key={n} title={variableHint(n)}>
              <dt className="type-caption text-text-2">{columnLabel(n)}</dt>
              <dd className="type-figure text-[22px] leading-8" title={exact(totals![n].value)}>{totals![n].value === 0 ? "–" : fmtCompact(totals![n].value)}</dd>
            </div>
          ))}
        </dl>
      )}
    />
  );
}
