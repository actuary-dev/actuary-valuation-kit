import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, TrendingDown, TrendingUp } from "lucide-react";
import type { ReactNode } from "react";
import { useAssistantStatus } from "@/api/assistant";
import { useCatalog, useOutput, usePair, useRun, useRuns, useWorkspaces } from "@/api/client";
import type { Change, Headline, OutputFile, RunDetail, RunMeta, Workspace } from "@/api/types";
import { Effects, Waterfall, type MovementBar } from "@/components/Movement";
import { Skeleton, Stat } from "@/components/ui";
import { useReview } from "@/features/RunReview";
import { explain, headlineFigure, opens, Reason, TraceButton, type Figure } from "@/features/Trace";
import { Present, PresentAnswer } from "@/features/Slide";
import { cn, exact, fmtCell, fmtCompact, fmtDate, fmtPct, fmtStep, fmtTime } from "@/lib/format";
import { caseLabel, columnLabel, productLabel, prose, readable, variableHint } from "@/lib/labels";
import { monthsOf, whatIf } from "@/lib/questions";
import { leadMeasure, signText, statisticLabel } from "@/lib/reporting";
import { navigate } from "@/shell/router";
import { useAssistant } from "@/store/assistant";
import { useQuickRun } from "@/store/quickRun";
import { useStudio } from "@/store/studio";

/** The finished run of the same kind before this one: of the same run file where there is one,
 *  and for the first run of an imported list the one of the month before. */
export function runBefore(run: RunMeta, runs: RunMeta[], books: Workspace[] = []): RunMeta | undefined {
  const earlier = runs
    .filter((r) => r.id !== run.id && r.status === "completed" && r.run_type === run.run_type && r.created < run.created)
    .sort((a, b) => b.created.localeCompare(a.created));
  const own = earlier.filter((r) => r.workspace === run.workspace);
  return own.find((r) => r.run_file === run.run_file) ?? own[0]
    ?? monthsOf(run.workspace, books).map((id) => earlier.find((r) => r.workspace === id && r.valuation_date <= run.valuation_date)).find(Boolean);
}

/** A later valuation date moves every figure: policies age, start and end in between. */
export const moved = (from: RunMeta, to: RunMeta) => from.valuation_date === to.valuation_date ? []
  : [`Valuation date: ${fmtDate(from.valuation_date)} → ${fmtDate(to.valuation_date)}, so policies aged, started or ended`];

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

function Shell({ label, value, note, sign, trace, aside, present, children }: { present?: ReactNode; label: string; value: number | null; note: string; sign?: string; trace?: (figure: ReactNode) => ReactNode; aside?: ReactNode; children?: ReactNode }) {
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
          {sign && <p className="type-small mt-1">{sign}</p>}
          {present && <div className="mt-4">{present}</div>}
        </div>
        {aside && <div className="min-w-0 @3xl/main:border-l @3xl/main:border-border @3xl/main:pl-8">{aside}</div>}
      </div>
      {children}
    </section>
  );
}

/** One product's answer: the figure asked for, what moved since the run before, then the rest. */
export function Answer({ detail, items: every }: { detail: RunDetail; items: Headline[] }) {
  // A roll-forward writes its opening position in folders of their own: those are no cases.
  const base = every.find((h) => h.case === "Base" && !h.file.includes("/")) ?? every.find((h) => h.case === "Base") ?? every[0];
  const items = every.filter((h) => h === base || h.case !== base.case);
  const { run } = detail;
  const catalog = useCatalog();
  const runs = useRuns();
  const lead = leadMeasure(Object.keys(base.values));
  const outputs = new Map((catalog.data?.[base.product]?.outputs ?? []).map((o) => [o.name, o]));
  const hint = (name: string) => [columnLabel(name), prose(outputs.get(name)?.definition), variableHint(name)].filter(Boolean).join("\n");
  const figureOf = (measure: string) => headlineFigure(run.id, base, measure);
  const books = useWorkspaces();
  const before = runBefore(run, runs.data?.runs ?? [], books.data?.workspaces);
  if (!lead) return null;
  const who = run.products.length === 1 && run.policies ? `${run.policies.toLocaleString("en-GB")} ${productLabel(base.product)} policies` : productLabel(base.product);
  const amount = base.values[lead];
  const stresses = Object.entries(base.values).filter(([name]) => name.startsWith("CAPITAL_"));
  const others = Object.entries(base.values).filter(([name]) => name !== lead && !name.startsWith("CAPITAL_"));
  const statistic = statisticLabel(base);
  const note = [run.currency, `${who} on ${fmtStep(run.valuation_date, base.step, "long")}`, base.case !== "Base" && caseLabel(base.case), statistic !== "Single path" && statistic].filter(Boolean).join(" · ");
  return (
    <Shell
      label={columnLabel(lead)}
      value={amount}
      sign={signText(lead, amount)}
      note={[amount !== null && Math.abs(amount) >= 1e4 && fmtCell(amount), note].filter(Boolean).join(" · ")}
      present={<PresentAnswer detail={detail} base={base} items={items} measure={lead} note={note} before={before} />}
      trace={(figure) => <TraceButton title={`${hint(lead)}\nPress to see how it is calculated`} measure={lead} figure={figureOf(lead)}>{figure}</TraceButton>}
      aside={stresses.length > 0 ? <Stresses values={stresses} why={(measure) => explain(figureOf(measure))} /> : items.length > 1 ? <CaseEffects run={run.id} base={base} items={items} measure={lead} /> : before ? <Since key={before.id} detail={detail} before={before} now={base} measure={lead} /> : <Next first={runs.isSuccess} run={run} />}
    >
      {others.length > 0 && (
        <div className="border-t border-border px-5 py-4 @3xl/main:px-6">
          <h3 className="type-overline mb-2.5 text-text-2">Also on this date</h3>
          <div className="grid grid-cols-2 gap-2.5 @3xl/main:grid-cols-4">
            {others.map(([name, value]) => {
              const large = value !== null && Math.abs(value) >= 1e4;
              return (
                <TraceButton key={name} title={hint(name)} measure={name} figure={figureOf(name)}>
                  <Stat hint={hint(name)} label={columnLabel(name)} value={large || value === 0 ? fmtCompact(value) : fmtCell(value)} sub={large ? fmtCell(value) : undefined} />
                </TraceButton>
              );
            })}
          </div>
        </div>
      )}
    </Shell>
  );
}

/** The change one case makes to a figure, or null when either is missing. */
export function caseChange(run: string, base: Headline, item: Headline, measure: string): Figure | null {
  const [from, to] = [base.values[measure], item.values[measure]];
  if (typeof from !== "number" || typeof to !== "number" || base.scenarios > 1) return null;
  const target = { run, product: base.product, measure, step: base.step };
  return { is: "change", label: `What ${caseLabel(item.case)} changes`, from: { name: caseLabel(base.case), value: from, figure: headlineFigure(run, base, measure), target: { ...target, case: base.case } }, to: { name: caseLabel(item.case), value: to, figure: headlineFigure(run, item, measure), target: { ...target, case: item.case } } };
}

/** The change of a figure from one run to another. */
export function runChange(a: RunMeta, b: RunMeta, from: Headline, to: Headline, measure: string): Figure | null {
  const [was, is] = [from.values[measure], to.values[measure]];
  if (typeof was !== "number" || typeof is !== "number" || from.scenarios > 1 || to.scenarios > 1) return null;
  const target = { product: to.product, measure, step: to.step };
  return { is: "change", label: `Change in ${columnLabel(measure)}`, from: { name: a.label, value: was, figure: headlineFigure(a.id, from, measure), target: { ...target, run: a.id, case: from.case } }, to: { name: b.label, value: is, figure: headlineFigure(b.id, to, measure), target: { ...target, run: b.id, case: to.case } } };
}

/** What each case of this run does to the figure, the largest effect first. */
function CaseEffects({ run, base, items, measure }: { run: string; base: Headline; items: Headline[]; measure: string }) {
  const from = base.values[measure];
  const setPart = useStudio((s) => s.setPart);
  const bars = items.filter((h) => h !== base).flatMap((h) => {
    const to = h.values[measure];
    return typeof to === "number" && typeof from === "number" ? [{ label: caseLabel(h.case), value: to - from, why: opens(caseChange(run, base, h, measure)) }] : [];
  });
  const [only] = bars;
  if (!only) return <p className="text-text-2">The effect of the cases on this figure is not available.</p>;
  return (
    <div>
      {bars.length > 1 ? <><p className="type-subhead mb-2">What each case changes</p><Effects bars={bars} /></> : <>
        <p className="type-small text-text-2">With <span className="font-medium text-text">{only.label}</span></p>
        <p className="mt-1 flex flex-wrap items-baseline gap-x-2.5" title={exact(only.value)}>
          <span className="type-figure text-[26px] leading-9"><Reason figure={caseChange(run, base, items.find((h) => h !== base)!, measure)} label={only.label}>{only.value ? `${only.value > 0 ? "+" : ""}${fmtCompact(only.value)}` : "No change"}</Reason></span>
          {!!(only.value && from) && <span className="font-medium text-text-2">{fmtPct((only.value / Math.abs(from!)) * 100, 1)}</span>}
        </p>
      </>}
      <button className="type-small mt-3 inline-flex items-center gap-1 font-medium text-accent-text hover:underline" onClick={() => setPart("policies")}>See which policies drive it <ArrowRight size={14} aria-hidden="true" /></button>
    </div>
  );
}

/** The stress alone: the heading of the list says that it is capital. */
const stressName = (measure: string) => columnLabel(measure).replace(/^Capital for the (.)(.*) stress$/, (_, first: string, rest: string) => first.toUpperCase() + rest);

/** The capital each stress asks for by itself, before the stresses are combined. */
function Stresses({ values, why }: { values: [string, number | null][]; why: (measure: string) => void }) {
  return (
    <div>
      <p className="type-subhead">What each stress asks for by itself</p>
      <p className="type-small mt-0.5 mb-2 text-text-2">The total is less than their sum, because the stresses are not expected together.</p>
      <Effects bars={values.flatMap(([name, value]) => (value ? [{ label: stressName(name), value, why: () => why(name) }] : []))} />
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
  const title = <p className="type-small text-text-2">{before.valuation_date === detail.run.valuation_date
    ? <>Since “<span className="font-medium text-text">{before.label}</span>”, {fmtTime(before.created)}</>
    : <>Since <span className="font-medium text-text">{fmtDate(before.valuation_date, "long")}</span>, in “{before.label}”</>}</p>;
  if (!other.data || (!pair.data && !pair.error)) return other.error ? title : <div>{title}<Skeleton className="mt-2 h-8 w-40" /><Skeleton className="mt-3 h-4 w-64" /></div>;
  const was = other.data.headline.find((h) => h.product === now.product && h.case === now.case);
  const same = !!was && !pair.data?.blocked && !!pair.data && was.statistic === now.statistic && was.measure === now.measure && was.step === now.step;
  const a = was?.values[measure];
  const b = now.values[measure];
  if (!same || a === null || a === undefined || b === null)
    return <div>{title}<p className="mt-2">The two runs measure something different here, so no change is shown.</p>{link}</div>;
  const change = b - a;
  const why = [...moved(before, detail.run), ...reasons(detail.changes, other.data.changes)];
  const differs = pair.data!.checks.filter((c) => c.status === "differs").map((c) => c.aspect.replace(/(?<= · )[A-Z][A-Z0-9_]*$/, productLabel));
  const Icon = change > 0 ? TrendingUp : TrendingDown;
  return (
    <div>
      {title}
      {change === 0 ? <p className="type-title mt-1.5">No change</p> : (
        <p className="mt-1 flex flex-wrap items-baseline gap-x-2.5" title={exact(change)}>
          <Icon size={19} className="self-center text-text-2" aria-hidden="true" />
          <span className="type-figure text-[26px] leading-9"><Reason figure={runChange(before, detail.run, was, now, measure)} label="the change since the run before">{change > 0 ? `+${fmtCompact(change)}` : fmtCompact(change)}</Reason></span>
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

/** With nothing to compare yet, the step that makes a comparison. A what-if runs on one press. */
function Next({ first, run }: { first: boolean; run: RunMeta }) {
  const status = useAssistantStatus();
  const assistant = useAssistant();
  const quick = useQuickRun();
  const setOpenRun = useStudio((s) => s.setOpenRun);
  const review = useReview((s) => s.show);
  const client = useQueryClient();
  const press = async (text: string) => {
    const change = whatIf(text)!;
    const outcome = await quick.start(run.workspace, run.run_file, text, { label: change.label, settings: { Cases: [change.case] } });
    if (outcome?.is === "review") review();
    if (outcome?.is !== "started") return;
    void client.invalidateQueries({ queryKey: ["runs"] });
    setOpenRun(outcome.run);
  };
  if (!first) return <Skeleton className="h-20" />;
  return (
    <div>
      <p className="type-subhead">See what moves it</p>
      <p className="type-small mt-0.5 text-text-2">Change one thing and the difference is shown in this place.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {run.run_type === "Valuation"
          ? ["What if deaths are 10% higher?", "What if 10% more policyholders lapse?", "What if interest is 1% lower?"].map((text) => <button key={text} disabled={!!quick.busy} onClick={() => void press(text)} className={idea}>{quick.busy === text ? "Running…" : text}</button>)
          : <button className={idea} onClick={() => navigate("assumptions")}>Change an assumption</button>}
        {status?.available && <button className={idea} onClick={() => { assistant.show(); void assistant.ask("Explain this result"); }}>Explain this result</button>}
      </div>
      {quick.problem && <p role="alert" className="type-small mt-2 text-neg">{quick.problem}</p>}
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
  const beside = names.filter((n) => n !== lead && /^LOSS_COMPONENT$|^BEL_CURRENT$|^RA_CURRENT$/.test(n) && totals![n].value !== null && !totals![n].missing).slice(0, 4);
  const margin = rolled(totals!, "CSM", (name) => explain(written(name)));
  const others = BALANCES.slice(1).map(([balance, name]) => [balance, name, rolled(totals!, balance, (name) => explain(written(name)))] as const).filter(([, , steps]) => steps);
  const written = (measure: string): Figure => ({ is: "written", run: detail.run.id, label: columnLabel(measure), measure, value: totals![measure]?.value ?? null, file: file.path, where: `All contract groups on ${fmtDate(detail.run.valuation_date, "long")}`, groups: true });
  const figures = beside.length > 0 && (
    <dl className={cn("grid gap-x-6 gap-y-3", beside.length > 1 && "grid-cols-2")}>
      {beside.map((n) => (
        <div key={n} title={variableHint(n)}>
          <dt className="type-caption text-text-2">{columnLabel(n)}</dt>
          <dd className="type-figure text-[22px] leading-8" title={exact(totals![n].value)}><Reason figure={written(n)} label={columnLabel(n)}>{totals![n].value === 0 ? "–" : fmtCompact(totals![n].value)}</Reason></dd>
        </div>
      ))}
    </dl>
  );
  const at = (name: string) => totals![name]?.value ?? null;
  const steps: MovementBar[] = STEPS.flatMap(([step, label]) => { const value = at(`CSM_${step}`); return value ? [{ label, value }] : []; });
  const [start, end] = [at("CSM_OPENING"), at("CSM_CLOSING")];
  const gap = (end ?? 0) - (start ?? 0) - steps.reduce((sum, s) => sum + s.value, 0);
  if (Math.abs(gap) > Math.max(Math.abs(end ?? 0), ...steps.map((s) => Math.abs(s.value))) * 1e-6) steps.push({ label: "Not explained", value: gap });
  const groups = `all ${table.data.total.toLocaleString("en-GB")} contract groups on ${fmtDate(detail.run.valuation_date, "long")}`;
  const amounts = [lead, ...beside].flatMap((n) => { const value = totals![n].value; return value === null ? [] : [{ label: columnLabel(n), value }]; });
  return (
    <Shell
      present={<Present data={{
        title: columnLabel(lead), figure: totals![lead].value, note: [Math.abs(totals![lead].value!) >= 1e4 && fmtCell(totals![lead].value), detail.run.currency, groups].filter(Boolean).join(" · "),
        chart: margin && start !== null && end !== null ? { kind: "steps", title: "The service margin from opening to closing", start, end, bars: steps } : { kind: "bars", title: "Beside the service margin", bars: amounts },
        table: [[detail.run.currency ? `Amounts in ${detail.run.currency}` : "", fmtDate(detail.run.valuation_date, "long")], ...(margin ? [["Opening", start], ...steps.map((s) => [s.label, s.value]), ["Closing", end]] : amounts.map((a) => [a.label, a.value]))],
      }} />}
      label={columnLabel(lead)}
      value={totals![lead].value}
      trace={(figure) => <Reason figure={written(lead)} label={columnLabel(lead)}>{figure}</Reason>}
      note={[Math.abs(totals![lead].value!) >= 1e4 && fmtCell(totals![lead].value), detail.run.currency, groups].filter(Boolean).join(" · ")}
      aside={margin ? <><p className="type-subhead mb-1">From opening to closing</p>{margin}</> : figures}
    >
      {margin && (
        <div className="grid gap-x-8 gap-y-5 border-t border-border p-5 @3xl/main:grid-cols-2 @3xl/main:p-6">
          {others.map(([balance, name, steps]) => <section key={balance}><h3 className="type-subhead mb-1">{name}</h3>{steps}</section>)}
          {figures}
        </div>
      )}
    </Shell>
  );
}

const STEPS = [["NEW_BUSINESS", "New business"], ["INTEREST", "Interest"], ["EXPERIENCE", "Experience"], ["ASSUMPTIONS", "Changed assumptions"], ["RELEASE", "Released"]] as const;
const BALANCES = [["CSM", "Contractual service margin"], ["LOSS_COMPONENT", "Loss component"], ["RI_CSM", "Reinsurance margin"], ["LOSS_RECOVERY_COMPONENT", "Loss recovery component"]] as const;

/** One balance of the book from its opening to its closing, or null when it does not move. */
function rolled(totals: Record<string, { value: number | null }>, balance: string, explained: (measure: string) => void) {
  const at = (step: string) => totals[`${balance}_${step}`]?.value ?? null;
  const [start, end] = [at("OPENING"), at("CLOSING")];
  const bars = STEPS.flatMap(([step, label]) => { const value = at(step); return value ? [{ label, value, why: () => explained(`${balance}_${step}`) }] : []; });
  return start === null || end === null || !(start || end || bars.length) ? null
    : <Waterfall start={{ label: "Opening", value: start, why: () => explained(`${balance}_OPENING`) }} bars={bars} end={{ label: "Closing", value: end, why: () => explained(`${balance}_CLOSING`) }} />;
}
