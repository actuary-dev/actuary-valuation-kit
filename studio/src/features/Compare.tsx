import { ArrowLeftRight, GitCompare } from "lucide-react";
import { useState } from "react";
import { useMovers, useOutput, usePair, useRun, useRuns, useSeries } from "@/api/client";
import type { PairCheck, PolicyComparison, RunDetail } from "@/api/types";
import { LineChart } from "@/components/LineChart";
import { Button, Card, Empty, Notice, PageHeader, Select, Spinner } from "@/components/ui";
import { cn, columnLabel, fmtNumber, fmtPct, titleCase } from "@/lib/format";
import { commonPaths, projection, statisticLabel } from "@/lib/reporting";
import { useStudio } from "@/store/studio";

export function CompareScreen() {
  const { compare, setCompare } = useStudio();
  const runs = useRuns();
  const done = (runs.data?.runs ?? []).filter((r) => r.status === "completed");
  const [a, b] = compare;
  const options: [string, string][] = [["", "Choose a run…"], ...done.map((r): [string, string] => [r.id, `${r.label} · ${r.run_type} · ${r.created.slice(0, 16).replace("T", " ")}`])];
  const left = useRun(a);
  const right = useRun(b);
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Compare" subtitle="Two completed runs: what differs in their setup, their headline figures, each output by projection step and the policies that moved most." />
      <div className="flex flex-wrap items-center gap-2">
        <span className="type-small font-semibold">A</span>
        <Select label="Run A" className="w-full max-w-[26rem]" value={a ?? ""} onChange={(v) => setCompare([v || null, b])} options={options} />
        <Button variant="ghost" icon={<ArrowLeftRight size={14} />} onClick={() => setCompare([b, a])} aria-label="Swap" />
        <span className="type-small font-semibold">B</span>
        <Select label="Run B" className="w-full max-w-[26rem]" value={b ?? ""} onChange={(v) => setCompare([a, v || null])} options={options} />
      </div>
      {!a || !b ? (
        <Card>
          <Empty icon={<GitCompare size={32} />} title="Choose two runs">
            For example the base valuation and the same run with a lapse table changed. B is read as the change from A.
          </Empty>
        </Card>
      ) : !left.data || !right.data ? (
        <Spinner />
      ) : (
        <Comparison key={`${a}/${b}`} a={left.data} b={right.data} />
      )}
    </div>
  );
}

function settingsDiff(a: Record<string, unknown>, b: Record<string, unknown>) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  keys.delete("Inputs");
  keys.delete("Output_path");
  keys.delete("Scope_Digest");
  return Array.from(keys)
    .filter((k) => JSON.stringify(a[k]) !== JSON.stringify(b[k]))
    .map((k) => ({ key: k, a: a[k], b: b[k] }));
}

function inputDiff(a: Record<string, unknown>, b: Record<string, unknown>) {
  const replaceOf = (run: Record<string, unknown>) => ((run.Inputs as Record<string, unknown> | undefined)?.Replace as Record<string, unknown>) ?? {};
  const ra = replaceOf(a);
  const rb = replaceOf(b);
  const keys = new Set([...Object.keys(ra), ...Object.keys(rb)]);
  const path = (v: unknown) => (typeof v === "string" ? v : ((v as { Path?: string } | undefined)?.Path ?? ""));
  const local = (p: string) => /[\\/]runs[\\/][^\\/]+[\\/]inputs[\\/]/.test(p);
  return Array.from(keys)
    .filter((k) => local(path(ra[k])) || local(path(rb[k])) || path(ra[k]) !== path(rb[k]))
    .map((k) => ({ key: k, a: local(path(ra[k])) ? "edited copy" : path(ra[k]) ? "stored" : "–", b: local(path(rb[k])) ? "edited copy" : path(rb[k]) ? "stored" : "–" }));
}

function Comparison({ a, b }: { a: RunDetail; b: RunDetail }) {
  const pair = usePair(a.run.id, b.run.id);
  const blocked = pair.data?.blocked ?? false;
  const settings = settingsDiff(a.run_file, b.run_file);
  const inputs = inputDiff(a.run_file, b.run_file);
  const pairs = a.headline
    .map((h) => ({ a: h, b: b.headline.find((x) => x.product === h.product && x.case === h.case && x.file === h.file) }))
    .filter((p) => p.b);
  return (
    <div className="flex flex-col gap-4">
      <Comparability a={a.run.id} b={b.run.id} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card title="Setup differences" padded={false}>
          {settings.length + inputs.length === 0 ? (
            <div className="type-small p-4 text-text-2">Same run-file settings and the same input locations. Edited tables can still differ: see each run's changes.</div>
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
                    <td className="font-medium">{d.key}</td>
                    <td className="max-w-[16rem] truncate font-mono text-[12px]" title={JSON.stringify(d.a)}>
                      {JSON.stringify(d.a) ?? "–"}
                    </td>
                    <td className="max-w-[16rem] truncate font-mono text-[12px]" title={JSON.stringify(d.b)}>
                      {JSON.stringify(d.b) ?? "–"}
                    </td>
                  </tr>
                ))}
                {inputs.map((d) => (
                  <tr key={d.key}>
                    <td className="font-medium">{d.key}</td>
                    <td>{d.a}</td>
                    <td>{d.b}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card title="Changes each run made to its base" padded={false}>
          <div className="grid grid-cols-2 divide-x divide-border">
            {[a, b].map((run, i) => (
              <div key={run.run.id} className="p-3">
                <div className="type-caption mb-1 text-text-2">{i === 0 ? "A" : "B"} · {run.run.label}</div>
                {run.changes.length ? (
                  <ul className="type-small flex flex-col gap-1">
                    {run.changes.map((c, j) => (
                      <li key={j}>
                        <span className="font-medium">{c.name}</span> <span className="text-text-2">{c.detail}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="type-small text-text-3">Base run file</div>
                )}
              </div>
            ))}
          </div>
        </Card>
      </div>
      {!pair.data && !pair.error && <Spinner label="Checking whether the runs can be compared" />}
      {(pair.data || pair.error) && pairs.map(({ a: ha, b: hb }) => (
        <Card key={ha.file} title={`${titleCase(ha.product)} · ${ha.case} · step ${ha.step}`}
          subtitle={`${ha.file} · A · ${statisticLabel(ha)}  /  B · ${statisticLabel(hb!)}`} padded={false}>
          {(ha.measure !== hb!.measure || ha.statistic !== hb!.statistic || ha.step !== hb!.step) && (
            <Notice tone="warn" className="m-3">Different statistics, measures or steps. Differences are unavailable.</Notice>
          )}
          <table className="grid-table w-full">
            <thead>
              <tr>
                <th>Measure</th>
                <th className="num">A</th>
                <th className="num">B</th>
                <th className="num">B − A</th>
                <th className="num">Change</th>
              </tr>
            </thead>
            <tbody>
              {Object.keys(ha.values).map((m) => {
                const va = ha.values[m];
                const vb = hb!.values[m];
                const comparable = !blocked && ha.measure === hb!.measure && ha.statistic === hb!.statistic && ha.step === hb!.step;
                const diff = comparable && va !== null && vb !== null && vb !== undefined ? vb - va : null;
                const pct = diff !== null && va ? (diff / Math.abs(va)) * 100 : null;
                return (
                  <tr key={m}>
                    <td className="font-medium">{columnLabel(m)}</td>
                    <td className="num">{fmtNumber(va)}</td>
                    <td className="num">{fmtNumber(vb)}</td>
                    <td className={cn("num", diff && diff > 0 ? "text-pos" : diff && diff < 0 ? "text-neg" : "")}>{fmtNumber(diff)}</td>
                    <td className="num">{fmtPct(pct)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      ))}
      {pair.data && <Overlay a={a} b={b} blocked={blocked} />}
      {pair.data && !blocked && <Movers a={a} b={b} pair={pair.data.digest} />}
    </div>
  );
}

const pairTone: Record<PairCheck["status"], string> = { same: "text-text-3", differs: "text-warn", unknown: "text-warn" };

/** What the two run records share. A difference marked review must be accepted before B − A is read as one movement. */
export function Comparability({ a, b }: { a: string; b: string }) {
  const pair = usePair(a, b);
  if (!pair.data) return pair.error ? <Notice tone="warn">{String(pair.error.message)}</Notice> : null;
  const { checks, review, blocked } = pair.data;
  const open = checks.filter((c) => c.status !== "same");
  return (
    <Card
      title="Can B be read against A?"
      subtitle={blocked ? "No. Amounts in different currencies cannot be subtracted, so differences are not shown." : review ? `${review} difference${review === 1 ? "" : "s"} to accept before reading B − A as one movement` : "The run records agree on every recorded aspect"}
      padded={false}
    >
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
          {[...open, ...checks.filter((c) => c.status === "same")].map((c) => (
            <tr key={c.aspect}>
              <td className={cn("font-medium", pairTone[c.status])}>
                {c.aspect}
                {c.effect === "review" && <span className="type-caption ml-2 text-warn">review</span>}
                {c.effect === "block" && <span className="type-caption ml-2 text-neg">blocks</span>}
              </td>
              <td className="max-w-[12rem] truncate font-mono text-[12px]" title={c.a ?? ""}>{c.a ?? "–"}</td>
              <td className="max-w-[12rem] truncate font-mono text-[12px]" title={c.b ?? ""}>{c.b ?? "–"}</td>
              <td className="type-small min-w-[16rem] whitespace-normal text-text-2">{c.status === "same" ? "Same" : c.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

/** Discover compatible measures from the schemas. Never use the page as the comparison population. */
function useCommonOutput(a: RunDetail, b: RunDetail, kind: "aggregate" | "seriatim") {
  const common = a.files.filter((f) => f.kind === kind && b.files.some((g) => g.path === f.path && g.kind === kind));
  const [path, setPath] = useState("");
  const file = common.find((f) => f.path === path) ?? common[0];
  const left = useOutput(a.run.id, file?.path ?? null, { limit: 1 });
  const right = useOutput(b.run.id, file?.path ?? null, { limit: 1 });
  const first = left.isPlaceholderData ? undefined : left.data;
  const second = right.isPlaceholderData ? undefined : right.data;
  const exclude = new Set(["Policy_Number", "Projection_Step", "Calendar_Month", "Policy_Month", "Scenario", "Modal_Factor"]);
  const columns = first && second ? first.columns.filter((c) =>
    !exclude.has(c) && second.columns.includes(c) &&
    (kind === "seriatim" || [first, second].every((page) => ["int", "float"].includes(page.dtypes[c])))
  ) : [];
  const [column, setColumn] = useState("");
  const chosen = columns.includes(column) ? column : columns.find((c) => c.includes("be_reserves")) ?? columns[0] ?? "";
  const [selected, setSelected] = useState("");
  const problem = left.error?.message ?? right.error?.message ?? (first && second && !chosen ? "No shared measures in these outputs." : null);
  const controls = (
    <>
      {common.length > 1 && <label className="flex flex-col gap-1">Output <Select className="h-8 max-w-52" value={file.path} onChange={(v) => { setPath(v); setColumn(""); setSelected(""); }} options={common.map((f) => f.path)} /></label>}
      {!!chosen && <label className="flex flex-col gap-1">Measure <Select className="h-8 max-w-64" value={chosen} onChange={setColumn} options={columns.map((c): [string, string] => [c, columnLabel(c)])} /></label>}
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
      title="Output by projection step"
      subtitle={`${scenario ? `Individual path ${scenario} · ` : ""}A solid, B dashed. Gaps indicate missing values.`}
      actions={<div className="type-small flex flex-wrap items-center gap-2">
        {controls}
        {paths.length > 0 && <label className="flex flex-col gap-1">Path <Select className="h-8 max-w-40" value={scenario} onChange={setSelected} options={paths} /></label>}
      </div>}
    >
      {!!unmatched && <Notice tone="warn">{unmatched} scenario IDs occur in just one run. Only shared paths are available.</Notice>}
      {issue ? <Notice tone="warn">{issue}</Notice> : !sa.data || !sb.data ? <Spinner /> : !data ? (
        <Notice tone="warn">Check both outputs for missing or duplicate projection steps.</Notice>
      ) : (
        <LineChart
          x={data.x}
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

function MovementSummary({ report: m }: { report: PolicyComparison }) {
  const net = m.total_a === null || m.total_b === null ? null : m.total_b - m.total_a;
  const amounts: [string, number | null, boolean][] = [
    ["Total A", m.total_a, false],
    ["Continuing", m.bridge?.matched ?? null, true],
    ["Entered", m.bridge?.entered ?? null, true],
    ["Exited", m.bridge?.exited ?? null, true],
    ["Total B", m.total_b, false],
    ["Net change", net, true],
  ];
  return (
    <div className="border-b border-border">
      {m.additive ? (
        <dl className="grid grid-cols-3 lg:grid-cols-6">
          {amounts.map(([name, value, signed]) => (
            <div key={name} className={cn("min-w-0 px-4 py-3", name === "Net change" && "bg-accent-soft text-accent-text")}>
              <dt className="type-caption text-text-2">{name}</dt>
              <dd className="mt-1 truncate text-lg font-semibold tabular-nums" title={String(value ?? "Unavailable")}>
                {signed && value !== null && value > 0 ? "+" : ""}{fmtNumber(value)}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="type-small px-4 pt-3">
          This measure has no approved book total{m.measure ? ` (${m.measure.kind})` : " (not in the output dictionary)"}. Differences cover matched policies.
        </p>
      )}
      {m.measure && (
        <p className="type-caption px-4 pt-2 text-text-2" title={m.measure.evidence}>
          {m.measure.kind} · {m.measure.units} · {m.measure.aggregation}
        </p>
      )}
      <div className="type-small flex flex-wrap gap-4 px-4 py-2 text-text-2">
        <span>{fmtNumber(m.matched)} matched</span>
        <span>{fmtNumber(m.only_b)} entered</span>
        <span>{fmtNumber(m.only_a)} exited</span>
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
        {file.path} · Full book{m?.scenario ? ` · Individual path ${m.scenario}` : ""}
        {m && <div>{m.step == null ? "Policy step unavailable" : `Policy step ${m.step}`} · Headline step {m.headline_step}</div>}
      </>}
      actions={<div className="type-small flex flex-wrap items-center gap-2">
        {controls}
        {m?.scenario && <label className="flex flex-col gap-1">Path <Select className="h-8 max-w-40" value={m.scenario} onChange={setSelected} options={m.scenarios} /></label>}
      </div>}
      padded={false}
    >
      {issue ? <Notice className="m-3" tone="warn">{issue} {selected && <Button size="sm" onClick={() => setSelected("")}>Reset path</Button>}</Notice> : !m ? (
        <Spinner />
      ) : (
        <>
          <MovementSummary report={m} />
          {!!(m.missing_a + m.missing_b) && <Notice className="m-3" tone="warn">Missing amounts · A {m.missing_a} · B {m.missing_b}. Affected totals and differences are unavailable.</Notice>}
          {!!(m.paths_only_a + m.paths_only_b) && <Notice className="m-3" tone="warn">Paths outside the comparison · A only {m.paths_only_a} · B only {m.paths_only_b}</Notice>}
          {m.rows.length ? (
            <div className="scroll-thin overflow-x-auto">
              <table className="grid-table w-full">
                <caption className="type-caption px-4 py-2 text-left text-text-2">Showing up to 25 policies by absolute change</caption>
                <thead>
                  <tr>
                    <th>Policy</th>
                    <th>Movement</th>
                    <th className="num">A</th>
                    <th className="num">B</th>
                    <th className="num">B − A</th>
                  </tr>
                </thead>
                <tbody>
                  {m.rows.map((r) => (
                    <tr key={r.id}>
                      <td className="font-medium">{r.id}</td>
                      <td>{{ matched: "Continuing", only_a: "Exited", only_b: "Entered" }[r.status]}</td>
                      <td className="num">{fmtNumber(r.a)}</td>
                      <td className="num">{fmtNumber(r.b)}</td>
                      <td className={cn("num", r.diff ? "font-medium" : "text-text-2")}>{fmtNumber(r.diff)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Notice className="m-3">No policies to compare.</Notice>}
        </>
      )}
    </Card>
  );
}
