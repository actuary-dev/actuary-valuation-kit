import { ArrowLeftRight, GitCompare } from "lucide-react";
import { useState } from "react";
import { useMovers, useOutput, usePair, useRun, useRuns, useSeries, useWorkspaces } from "@/api/client";
import type { Headline, PairCheck, PolicyComparison, RunDetail, RunMeta, Workspace } from "@/api/types";
import { LineChart } from "@/components/LineChart";
import { Button, Card, Chip, Empty, InfoTip, NoRun, Notice, Num, PageHeader, Select, Spinner, Unread } from "@/components/ui";
import { Effects } from "@/components/Movement";
import { caseChange, moved, reasons, runBefore, runChange } from "@/features/Answer";
import { headlineFigure, opens, Reason } from "@/features/Trace";
import { cn, columnFormat, fmtCell, fmtCompact, fmtDate, fmtNumber, fmtPct, fmtStep, fmtTime, NONE, runTypeLabel } from "@/lib/format";
import { caseLabel, columnLabel, outputLabel, productLabel, readable, variableHint } from "@/lib/labels";
import { commonPaths, leadMeasure, projection, statisticLabel } from "@/lib/reporting";
import { useStudio } from "@/store/studio";

export function CompareScreen() {
  const { compare, setCompare, workspace } = useStudio();
  const runs = useRuns();
  const books = useWorkspaces();
  const done = (runs.data?.runs ?? []).filter((r) => r.status === "completed");
  // Nothing chosen yet: the newest run of this book that has one of the same kind before it.
  const [a, b] = compare[0] || compare[1] ? compare : latestPair(done.filter((r) => !workspace || r.workspace === workspace), done, books.data?.workspaces);
  const options: [string, string][] = [["", runs.isSuccess && !done.length ? "No completed run yet" : "Choose a run"], ...done.map((r): [string, string] => [r.id, [r.label, !r.label.includes(fmtDate(r.valuation_date)) && `valued ${fmtDate(r.valuation_date)}`, runTypeLabel(r.run_type), fmtTime(r.created)].filter(Boolean).join(" · ")])];
  const left = useRun(a);
  const right = useRun(b);
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Compare" subtitle="Two completed runs: what differs in their setup, their headline figures, each output month by month, and the policies that moved most." />
      <div className="grid items-center gap-2 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
        <div className="flex items-center gap-2">
          <Side name="A" />
          <Select label="Run A" value={a ?? ""} onChange={(v) => setCompare([v || null, b])} options={options} />
        </div>
        <Button variant="ghost" icon={<ArrowLeftRight size={14} />} disabled={!a && !b} onClick={() => setCompare([b, a])} aria-label="Swap A and B" title="Swap A and B" />
        <div className="flex items-center gap-2">
          <Side name="B" />
          <Select label="Run B" value={b ?? ""} onChange={(v) => setCompare([a, v || null])} options={options} />
        </div>
      </div>
      {runs.error && !runs.data && <Unread what="The list of runs" error={runs.error} retry={runs.refetch} busy={runs.isFetching} />}
      {!a || !b ? (
        runs.isSuccess && done.length < 2 ? <NoRun icon={<GitCompare size={30} />} title="Two finished runs are needed">Ask a what-if on Home: it gives you a second run to compare.</NoRun> : <Card>
          <Empty icon={<GitCompare size={30} />} title="Choose two runs">
            For example a base valuation, and the same run with another lapse table. B is read as the change from A.
          </Empty>
        </Card>
      ) : a === b ? (
        <Notice>A and B are the same run. Choose another run for one of them.</Notice>
      ) : !left.data || !right.data ? (
        left.error && !left.data ? <Unread what="Run A" error={left.error} retry={left.refetch} busy={left.isFetching} />
        : right.error && !right.data ? <Unread what="Run B" error={right.error} retry={right.refetch} busy={right.isFetching} />
        : <Spinner label="Loading the two runs" />
      ) : (
        <Comparison key={`${a}/${b}`} a={left.data} b={right.data} />
      )}
    </div>
  );
}

function latestPair(runs: RunMeta[], all: RunMeta[], books?: Workspace[]): [string | null, string | null] {
  for (const run of [...runs].sort((x, y) => y.created.localeCompare(x.created))) {
    const before = runBefore(run, all, books);
    if (before) return [before.id, run.id];
  }
  return [null, null];
}

const Side = ({ name }: { name: string }) => <span aria-hidden="true" className="grid size-7 shrink-0 place-items-center rounded-full bg-accent-soft text-[12px] font-semibold text-accent-text">{name}</span>;

function settingsDiff(a: Record<string, unknown>, b: Record<string, unknown>) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  keys.delete("Inputs");
  keys.delete("Output_path");
  keys.delete("Scope_Digest");
  return Array.from(keys)
    .filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k]))
    .map((k) => ({ key: k, a: a[k], b: b[k] }));
}

function plain(value: unknown): string {
  if (value === undefined || value === null) return "Not set";
  const names = Array.isArray(value) ? value.map((v) => (v as { Name?: string } | null)?.Name) : [];
  return names.length && names.every(Boolean) ? names.join(", ") : typeof value === "string" ? value : JSON.stringify(value);
}

function inputDiff(a: Record<string, unknown>, b: Record<string, unknown>) {
  const replaceOf = (run: Record<string, unknown>) => ((run.Inputs as Record<string, unknown> | undefined)?.Replace as Record<string, unknown>) ?? {};
  const ra = replaceOf(a);
  const rb = replaceOf(b);
  const keys = new Set([...Object.keys(ra), ...Object.keys(rb)]);
  const path = (v: unknown) => (typeof v === "string" ? v : ((v as { Path?: string } | undefined)?.Path ?? ""));
  const local = (p: string) => /[\\/]runs[\\/][^\\/]+[\\/]inputs[\\/]/.test(p);
  const kept = (p: string) => (local(p) ? "Edited copy" : p ? "As stored" : NONE);
  return Array.from(keys)
    .filter((k) => local(path(ra[k])) || local(path(rb[k])) || path(ra[k]) !== path(rb[k]))
    .map((k) => ({ key: k, a: kept(path(ra[k])), b: kept(path(rb[k])) }));
}

function Comparison({ a, b }: { a: RunDetail; b: RunDetail }) {
  const pair = usePair(a.run.id, b.run.id);
  const blocked = pair.data?.blocked ?? false;
  const settings = settingsDiff(a.run_file, b.run_file);
  const inputs = inputDiff(a.run_file, b.run_file);
  const sameDay = a.run.valuation_date === b.run.valuation_date;
  const pairs = a.headline
    .map((h) => ({ a: h, b: b.headline.find((x) => x.product === h.product && x.case === h.case && x.file === h.file) }))
    .filter((p) => p.b);
  return (
    <div className="flex flex-col gap-4">
      {pair.data && <Verdict a={a} b={b} pairs={pairs} blocked={blocked} pair={pair.data.digest} />}
      {(!pair.data || !!pair.data.review || blocked) && <Comparability a={a.run.id} b={b.run.id} />}
      {!pair.data && !pair.error && <Spinner label="Checking whether the runs can be compared" />}
      {(pair.data || pair.error) && pairs.map(({ a: ha, b: hb }) => (
        <Card key={ha.file} title={`${productLabel(ha.product)} ${sameDay ? `on ${fmtStep(a.run.valuation_date, ha.step)}` : "at the valuation date of each run"}`}
          subtitle={[caseLabel(ha.case), statisticLabel(ha) === statisticLabel(hb!) ? statisticLabel(ha) : `A ${statisticLabel(ha)}, B ${statisticLabel(hb!)}`].join(" · ")} padded={false}>
          {(ha.measure !== hb!.measure || ha.statistic !== hb!.statistic || ha.step !== hb!.step) && (
            <Notice tone="warn" className="m-3">A and B show another statistic, measure or month here, so no differences are shown. Choose two runs of the same kind above.</Notice>
          )}
          <table className="grid-table w-full">
            <thead>
              <tr>
                <th>Measure</th>
                <th className="num">A</th>
                <th className="num">B</th>
                <th className="num">B − A</th>
                <th className="num">Change %</th>
              </tr>
            </thead>
            <tbody>
              {Object.keys(ha.values).map((m) => {
                const va = ha.values[m];
                const vb = hb!.values[m];
                const comparable = !blocked && ha.measure === hb!.measure && ha.statistic === hb!.statistic && ha.step === hb!.step;
                const diff = comparable && va !== null && vb !== null && vb !== undefined ? vb - va : null;
                const format = columnFormat([va, vb]);
                const pct = diff !== null && va ? (diff / Math.abs(va)) * 100 : null;
                return (
                  <tr key={m}>
                    <td className="font-medium" title={variableHint(m)}>{columnLabel(m)}</td>
                    {([[a, ha, va, "A"], [b, hb!, vb, "B"]] as const).map(([run, h, value, side]) => (
                      <td key={side} className="num"><Reason figure={typeof value === "number" ? headlineFigure(run.run.id, h, m) : null} label={`${columnLabel(m)} in ${side}`}><Num value={value} format={format} /></Reason></td>
                    ))}
                    <td className="num"><Reason figure={diff === null ? null : runChange(a.run, b.run, ha, hb!, m)} label={`change in ${columnLabel(m)}`}><Num value={diff} format={format} /></Reason></td>
                    <td className="num">{fmtPct(pct)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      ))}
      {(pair.data || pair.error) && <div className="grid grid-cols-1 items-start gap-4 @5xl/main:grid-cols-2">
        <Card title="Setup differences" padded={false}>
          {settings.length + inputs.length === 0 ? (
            <div className="type-small p-4 text-text-2">The settings and the input files are the same. Edited tables can still differ: see the changes of each run.</div>
          ) : (
            <table className="grid-table w-full">
              <thead>
                <tr>
                  <th>Setting or input</th>
                  <th>A</th>
                  <th>B</th>
                </tr>
              </thead>
              <tbody>
                {settings.map((d) => (
                  <tr key={d.key}>
                    <td className="font-medium" title={variableHint(d.key)}>{readable(d.key)}</td>
                    <td className="max-w-[16rem] truncate font-mono text-[12px]" title={JSON.stringify(d.a)}>
                      {plain(d.a)}
                    </td>
                    <td className="max-w-[16rem] truncate font-mono text-[12px]" title={JSON.stringify(d.b)}>
                      {plain(d.b)}
                    </td>
                  </tr>
                ))}
                {inputs.map((d) => (
                  <tr key={d.key}>
                    <td className="font-medium" title={variableHint(d.key)}>{readable(d.key)}</td>
                    <td>{d.a}</td>
                    <td>{d.b}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Changes made for each run" padded={false}>
          <div className="grid grid-cols-2 divide-x divide-border">
            {[a, b].map((run, i) => (
              <div key={run.run.id} className="min-w-0 p-4">
                <div className="type-caption mb-1.5 truncate text-text-2" title={run.run.label}>{i === 0 ? "A" : "B"} · {run.run.label}</div>
                {run.changes.length ? (
                  <ul className="type-small flex flex-col gap-1">
                    {run.changes.map((c, j) => (
                      <li key={j}>
                        <span className="font-medium">{c.name}</span> <span className="break-words text-text-2">{c.detail.replace(" -> ", " → ")}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="type-small text-text-2">None: the run file as it is stored</div>
                )}
              </div>
            ))}
          </div>
        </Card>
      </div>}
      {pair.data && <Overlay a={a} b={b} blocked={blocked} />}
      {pair.data && !blocked && <Movers a={a} b={b} pair={pair.data.digest} />}
      {pair.data && !pair.data.review && !blocked && <Comparability a={a.run.id} b={b.run.id} />}
    </div>
  );
}

/** The change of the figure the runs are read for, in one sentence, and what was changed. */
function Verdict({ a, b, pairs, blocked, pair }: { a: RunDetail; b: RunDetail; pairs: { a: Headline; b: Headline | undefined }[]; blocked: boolean; pair?: string | null }) {
  if (blocked) return null;
  const lines = pairs.flatMap(({ a: ha, b: hb }) => {
    const measure = leadMeasure(Object.keys(ha.values));
    const [va, vb] = [ha.values[measure], hb?.values[measure]];
    if (!measure || va === null || vb === null || vb === undefined || ha.measure !== hb!.measure || ha.statistic !== hb!.statistic || ha.step !== hb!.step) return [];
    return [{ key: ha.file, measure, where: [pairs.length > 1 && productLabel(ha.product), pairs.length > 1 && ha.case !== "Base" && caseLabel(ha.case)].filter(Boolean).join(", "), va, vb, change: vb - va, why: runChange(a.run, b.run, ha, hb!, measure) }];
  });
  const why = [...moved(a.run, b.run), ...reasons(b.changes, a.changes)];
  // Cases are listed by name, so two lists can read the same and still hold other values.
  const alike = settingsDiff(a.run_file, b.run_file).filter((d) => b.changes.some((c) => c.name === d.key && a.changes.some((o) => o.name === c.name && o.detail === c.detail)));
  why.push(...alike.map((d) => `${readable(d.key)}: the same names with other values`));
  // Two what-ifs share their base: then the effect of each run's own cases is what the reader came for.
  const own = pairs.length ? [a, b].flatMap((run, at) => {
    const base = at ? pairs[0].b! : pairs[0].a;
    const measure = leadMeasure(Object.keys(base.values));
    return run.headline.filter((h) => h.product === base.product && h !== base && !pairs.some((p) => p.a === h || p.b === h)).flatMap((h) => {
      const [from, to] = [base.values[measure], h.values[measure]];
      return typeof from === "number" && typeof to === "number" ? [{ label: `${caseLabel(h.case)} (${at ? "B" : "A"})`, value: to - from, figure: caseChange(run.run.id, base, h, measure) }] : [];
    });
  }) : [];
  const same = lines.length > 0 && lines.every((l) => l.change === 0);
  if (!lines.length) return null;
  // One what-if beside its base: its own effect is the answer, not that the base stayed.
  const only = same && own.length === 1 && lines.length === 1 ? own[0] : null;
  const shown = only ? [{ ...lines[0], where: only.label, vb: lines[0].va + only.value, change: only.value, why: only.figure }] : lines.slice(0, 3);
  return (
    <section className="rounded-2xl border border-border bg-surface p-5 shadow-[var(--shadow-1)] @3xl/main:p-6">
      <div className="grid gap-x-10 gap-y-5 @3xl/main:grid-cols-2">
        <div className="flex flex-col gap-4">
          {shown.map((l) => (
            <div key={l.key} title={variableHint(l.measure)}>
              <h2 className="type-subhead text-text-2">{columnLabel(l.measure)}{l.where && ` · ${l.where}`}{same && !only && own.length > 0 && ", before any case"}</h2>
              <p className="type-figure text-[36px] leading-[1.15] @3xl/main:text-[44px]" title={String(l.change)}><Reason figure={l.why} label={`change in ${columnLabel(l.measure)}`}>{l.change === 0 ? "No change" : `${l.change > 0 ? "+" : ""}${fmtCompact(l.change)}`}</Reason></p>
              <p className="type-small text-text-2">{l.change !== 0 && l.va !== 0 && `${fmtPct((l.change / Math.abs(l.va)) * 100, 1)}, `}from {fmtCompact(l.va)} {only ? "without it" : "in A"} to {fmtCompact(l.vb)} {only ? "with it" : "in B"}</p>
            </div>
          ))}
        </div>
        <div>
          {own.length > 0 && !only && <div className="mb-4">
            <h2 className="type-subhead mb-2">What each case changes</h2>
            <Effects bars={own.slice(0, 8).map((c) => ({ ...c, why: opens(c.figure) }))} />
          </div>}
          {lines.length === 1 && lines[0].change !== 0 && <Came a={a} b={b} measure={lines[0].measure} pair={pair} />}
          <h2 className="type-subhead">What is different in B</h2>
          {why.length ? <ul className="mt-1 list-disc space-y-1 pl-5 text-text-2">{why.slice(0, 6).map((line) => <li key={line} className="break-words">{line}</li>)}</ul>
            : <p className="mt-1 text-text-2">{a.run.run_file === b.run.run_file ? "No setting or table was edited in one run and not in the other." : `B starts from another run file, ${b.run.run_file}.`}</p>}
        </div>
      </div>
    </section>
  );
}

const pairTone: Record<PairCheck["status"], string> = { same: "text-text-2", differs: "text-warn", unknown: "text-warn" };

/** What the two run records share. A difference marked review must be accepted before B − A is read as one movement. */
export function Comparability({ a, b }: { a: string; b: string }) {
  const pair = usePair(a, b);
  const [every, setEvery] = useState(false);
  if (!pair.data) return pair.error ? <Unread what="What the two runs share" error={pair.error} retry={pair.refetch} busy={pair.isFetching} /> : null;
  const { checks, review, blocked } = pair.data;
  const open = checks.filter((c) => c.status !== "same");
  const same = checks.filter((c) => c.status === "same");
  return (
    <Card
      title="Can B be read against A?"
      subtitle={blocked ? "No. Amounts in different currencies cannot be subtracted, so differences are not shown." : review ? `${review} difference${review === 1 ? "" : "s"} to accept before reading B − A as one movement` : "Yes. The records of the two runs agree on every aspect"}
      padded={false}
      actions={same.length > 0 && <Button size="sm" variant="ghost" aria-expanded={every} onClick={() => setEvery(!every)}>{every ? "Only the differences" : `${same.length} the same`}</Button>}
    >
      {(open.length > 0 || every) && <div className="scroll-thin overflow-x-auto">
      <table className="grid-table w-full">
        <thead>
          <tr>
            <th>Aspect</th>
            <th>A</th>
            <th>B</th>
            <th>What it means</th>
          </tr>
        </thead>
        <tbody>
          {[...open, ...(every ? same : [])].map((c) => (
            <tr key={c.aspect}>
              <td className={cn("font-medium", pairTone[c.status])}>
                {c.aspect.replace(/(?<= · )[A-Z][A-Z0-9_]*$/, productLabel)}
                {c.effect === "review" && <Chip tone="warn" className="ml-2">review</Chip>}
                {c.effect === "block" && <Chip tone="bad" className="ml-2">blocks</Chip>}
              </td>
              <td className="max-w-[12rem] truncate font-mono text-[12px]" title={c.a ?? ""}>{short(c.a)}</td>
              <td className="max-w-[12rem] truncate font-mono text-[12px]" title={c.b ?? ""}>{short(c.b)}</td>
              <td className="type-small min-w-[16rem] whitespace-normal text-text-2">{c.status === "same" ? "Same" : c.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>}
    </Card>
  );
}

/** A fingerprint is shown by its first characters; the whole of it is on hover. */
const short = (value: string | null | undefined) => (value == null ? "Not recorded" : value.replace(/\b([0-9a-f]{8})[0-9a-f]{24,}\b/g, "$1…"));

/** Discover compatible measures from the schemas. Never use the page as the comparison population. */
function useCommonOutput(a: RunDetail, b: RunDetail, kind: "aggregate" | "seriatim") {
  const common = a.files.filter((f) => f.kind === kind && b.files.some((g) => g.path === f.path && g.kind === kind));
  const [path, setPath] = useState("");
  const file = common.find((f) => f.path === path) ?? common[0];
  const left = useOutput(a.run.id, file?.path ?? null, { limit: 1 });
  const right = useOutput(b.run.id, file?.path ?? null, { limit: 1 });
  const first = left.isPlaceholderData ? undefined : left.data;
  const second = right.isPlaceholderData ? undefined : right.data;
  const exclude = new Set(["Policy_Number", "Projection_Step", "Calendar_Month", "Policy_Month", "Scenario", "MODAL_FACTOR"]);
  const columns = first && second ? first.columns.filter((c) =>
    !exclude.has(c) && second.columns.includes(c) &&
    (kind === "seriatim" || [first, second].every((page) => ["int", "float"].includes(page.dtypes[c])))
  ) : [];
  const [column, setColumn] = useState("");
  const chosen = columns.includes(column) ? column : leadMeasure(columns) ?? "";
  const [selected, setSelected] = useState("");
  const problem = left.error?.message ?? right.error?.message ?? (first && second && !chosen ? "These outputs have no measure in common." : null);
  const controls = (
    <>
      {common.length > 1 && <label className="flex items-center gap-2">Output <Select className="h-8 max-w-52" value={file.path} onChange={(v) => { setPath(v); setColumn(""); setSelected(""); }} options={common.map((f): [string, string] => [f.path, `${f.product ? `${productLabel(f.product)} · ` : ""}${outputLabel(f)}`])} /></label>}
      {!!chosen && <label className="flex items-center gap-2">Measure <Select className="h-8 max-w-64" value={chosen} onChange={setColumn} options={columns.map((c): [string, string] => [c, columnLabel(c)])} /></label>}
    </>
  );
  return { file, first, second, chosen, selected, setSelected, problem, controls };
}

export function Overlay({ a, b, blocked = false }: { a: RunDetail; b: RunDetail; blocked?: boolean }) {
  const { file, first, second, chosen, selected, setSelected, problem, controls } = useCommonOutput(a, b, "aggregate");
  const { paths, error, unmatched } = commonPaths(first, second);
  const scenario = paths.includes(selected) ? selected : paths[0];
  const columns = chosen && !error ? ["Projection_Step", chosen] : [];
  const sa = useSeries(a.run.id, file?.path ?? null, columns, scenario);
  const sb = useSeries(b.run.id, file?.path ?? null, columns, scenario);
  if (!file) return null;
  const issue = problem ?? error ?? sa.error?.message ?? sb.error?.message;
  const data = sa.data && sb.data && projection(sa.data, [chosen], sb.data);
  return (
    <Card
      title="Output month by month"
      subtitle={`${scenario ? `Path ${scenario} · ` : ""}A is solid and B is dashed. A gap is a missing value.`}
      actions={<div className="type-small flex flex-wrap items-center gap-2">
        {controls}
        {paths.length > 0 && <label className="flex items-center gap-2">Path <Select className="h-8 max-w-40" value={scenario} onChange={setSelected} options={paths} /></label>}
      </div>}
    >
      {!!unmatched && <Notice tone="warn">{unmatched} {unmatched === 1 ? "path is" : "paths are"} in only one of the runs. Only paths in both can be shown.</Notice>}
      {issue ? <Notice tone="warn">{issue}</Notice> : !sa.data || !sb.data ? <div className="min-h-80"><Spinner label="Loading the series" /></div> : !data ? (
        <Notice tone="warn">Some months are missing or appear twice, so the lines cannot be drawn. Open each run and look at its months under Tables.</Notice>
      ) : (
        <LineChart
          x={data.x}
          from={a.run.valuation_date === b.run.valuation_date ? a.run.valuation_date : null}
          height={320}
          colors={["var(--chart-1)", "var(--chart-3)", "var(--chart-5)"]}
          series={[
            { name: `A · ${columnLabel(chosen)}`, values: data.series[0] },
            { name: `B · ${columnLabel(chosen)}`, values: data.series[1], dashed: true },
            ...(blocked ? [] : [{ name: "B − A", values: data.series[2] }]),
          ]}
        />
      )}
    </Card>
  );
}

/** The change split into the policies that left, that came in and that are in both runs. */
function Came({ a, b, measure, pair }: { a: RunDetail; b: RunDetail; measure: string; pair?: string | null }) {
  const file = a.files.find((f) => f.kind === "seriatim" && b.files.some((g) => g.path === f.path));
  const { data: m, isLoading } = useMovers(a.run.id, b.run.id, file?.path, measure, undefined, pair);
  const parts = m?.bridge;
  if (isLoading && a.run.valuation_date !== b.run.valuation_date) return <div className="mb-4"><Spinner label="Working out which policies changed it" /></div>;
  if (!m || !parts || !m.additive || m.step !== m.headline_step || !(m.only_a || m.only_b)) return null;
  const policies = (n: number) => `${fmtNumber(n)} ${n === 1 ? "policy" : "policies"}`;
  return (
    <div className="mb-4">
      <h2 className="type-subhead mb-2">Which policies changed it</h2>
      <Effects bars={[{ label: `${policies(m.only_a)} left`, value: parts.exited }, { label: `${policies(m.only_b)} came in`, value: parts.entered }, { label: `${policies(m.matched)} in both`, value: parts.matched }]} />
    </div>
  );
}

function MovementSummary({ report: m, sides }: { report: PolicyComparison; sides: [string, string] }) {
  const net = m.total_a === null || m.total_b === null ? null : m.total_b - m.total_a;
  const total = (side: string) => (side.length === 1 ? `Total in ${side}` : `${side}, total`);
  const amounts: [string, number | null, boolean][] = [
    [total(sides[0]), m.total_a, false],
    // The same policies on both sides: the net change says it all.
    ...(m.only_a || m.only_b ? [["Continuing", m.bridge?.matched ?? null, true], ["Entered", m.bridge?.entered ?? null, true], ["Exited", m.bridge?.exited ?? null, true]] as [string, number | null, boolean][] : []),
    [total(sides[1]), m.total_b, false],
    ["Net change", net, true],
  ];
  return (
    <div className="border-b border-border">
      {m.additive ? (
        <dl className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,12rem),1fr))]">
          {amounts.map(([name, value, signed]) => (
            <div key={name} className={cn("min-w-0 px-4 py-3", name === "Net change" && "bg-accent-soft text-accent-text")}>
              <dt className="type-caption text-text-2">{name}</dt>
              <dd className="mt-1 text-lg font-semibold tabular-nums [overflow-wrap:anywhere]" title={String(value ?? "Not available")}>
                {signed && value !== null && value > 0 ? "+" : ""}{fmtCell(value)}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="type-small px-4 pt-3">
          This measure cannot be added over the book{m.measure ? ` (${m.measure.kind})` : ", because the output dictionary does not have it"}. The differences cover the policies in both runs.
        </p>
      )}
      {m.measure && (
        <p className="type-caption px-4 pt-2 text-text-2" title={m.measure.evidence}>
          {m.measure.kind.replace(/^./, (c) => c.toUpperCase())}, in {m.measure.units} <InfoTip>{m.measure.aggregation}</InfoTip>
        </p>
      )}
      <div className="type-small flex flex-wrap gap-4 px-4 py-2 text-text-2">
        <span>{fmtNumber(m.matched)} {m.matched === 1 ? "policy" : "policies"} in both</span>
        {!!(m.only_a || m.only_b) && <><span>{fmtNumber(m.only_b)} entered</span><span>{fmtNumber(m.only_a)} exited</span></>}
      </div>
    </div>
  );
}

export function Movers({ a, b, pair }: { a: RunDetail; b: RunDetail; pair?: string | null }) {
  const { file, chosen, selected, setSelected, problem, controls } = useCommonOutput(a, b, "seriatim");
  const report = useMovers(a.run.id, b.run.id, file?.path, chosen, selected || undefined, pair);
  if (!file) return null;
  const issue = problem ?? report.error?.message;
  const m = report.data;
  return (
    <Card
      title="Largest policy movements"
      subtitle={<>
        Full book{m?.scenario ? ` · Path ${m.scenario}` : ""}
        {m && <div>{policyDate(m)}</div>}
      </>}
      actions={<div className="type-small flex flex-wrap items-center gap-2">
        {controls}
        {m?.scenario && <label className="flex items-center gap-2">Path <Select className="h-8 max-w-40" value={m.scenario} onChange={setSelected} options={m.scenarios} /></label>}
      </div>}
      padded={false}
    >
      {issue ? <Notice className="m-3" tone="warn">{issue} {selected && <Button size="sm" onClick={() => setSelected("")}>First path</Button>}</Notice> : !m ? (
        <Spinner label="Comparing the policies" />
      ) : (
        <MoverTable report={m} />
      )}
    </Card>
  );
}

/** Whether the values by policy and the figures of the result are of one date. */
export function policyDate(m: Pick<PolicyComparison, "step" | "headline_step" | "additive">): string {
  if (m.step == null) return "The date of the values by policy is not recorded.";
  if (m.step === m.headline_step) return `Same date as the result${m.additive ? ", and the policies add up to it" : ""}.`;
  return `The values by policy are of ${m.step < m.headline_step ? "an earlier" : "a later"} moment than the result, so they do not add up to it.`;
}

/** The policies behind a change, largest first, with what the whole book adds up to. */
export function MoverTable({ report: m, sides = ["A", "B"] }: { report: PolicyComparison; sides?: [string, string] }) {
  const format = columnFormat(m.rows.flatMap((r) => [r.a, r.b, r.diff]));
  return (
    <>
      <MovementSummary report={m} sides={sides} />
      {!!(m.missing_a + m.missing_b) && <Notice className="m-3" tone="warn">Some amounts are missing: {m.missing_a} in A and {m.missing_b} in B. The totals and differences they affect are not shown.</Notice>}
      {!!(m.paths_only_a + m.paths_only_b) && <Notice className="m-3" tone="warn">Some paths are outside the comparison: {m.paths_only_a} only in A and {m.paths_only_b} only in B.</Notice>}
      {m.rows.length ? (
        <div className="scroll-thin overflow-x-auto">
          <table className="grid-table w-full">
            <caption className="type-caption px-4 py-2 text-left text-text-2">The 25 policies that changed most, or fewer</caption>
            <thead>
              <tr>
                <th>Policy</th>
                <th>Movement</th>
                <th className="num">{sides[0]}</th>
                <th className="num">{sides[1]}</th>
                <th className="num">Change</th>
              </tr>
            </thead>
            <tbody>
              {m.rows.map((r) => (
                <tr key={r.id}>
                  <td className="font-medium">{r.id}</td>
                  <td>{{ matched: "Continuing", only_a: "Exited", only_b: "Entered" }[r.status]}</td>
                  <td className="num"><Num value={r.a} format={format} /></td>
                  <td className="num"><Num value={r.b} format={format} /></td>
                  <td className="num font-medium"><Num value={r.diff} format={format} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Notice className="m-3">There are no policies to compare.</Notice>}
    </>
  );
}
