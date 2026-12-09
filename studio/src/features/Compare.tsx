import { ArrowLeftRight, GitCompare } from "lucide-react";
import { useMemo, useState } from "react";
import { useOutput, useRun, useRuns, useSeries } from "@/api/client";
import type { RunDetail } from "@/api/types";
import { LineChart } from "@/components/LineChart";
import { Button, Card, Empty, Notice, PageHeader, Select, Spinner } from "@/components/ui";
import { cn, columnLabel, fmtNumber, fmtPct, titleCase } from "@/lib/format";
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
        <Select className="w-full max-w-[26rem]" value={a ?? ""} onChange={(v) => setCompare([v || null, b])} options={options} />
        <Button variant="ghost" icon={<ArrowLeftRight size={14} />} onClick={() => setCompare([b, a])} aria-label="Swap" />
        <span className="type-small font-semibold">B</span>
        <Select className="w-full max-w-[26rem]" value={b ?? ""} onChange={(v) => setCompare([a, v || null])} options={options} />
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
        <Comparison a={left.data} b={right.data} />
      )}
    </div>
  );
}

function settingsDiff(a: Record<string, unknown>, b: Record<string, unknown>) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  keys.delete("Inputs");
  keys.delete("Output_path");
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
  const settings = settingsDiff(a.run_file, b.run_file);
  const inputs = inputDiff(a.run_file, b.run_file);
  const pairs = a.headline
    .map((h) => ({ a: h, b: b.headline.find((x) => x.product === h.product && x.case === h.case) }))
    .filter((p) => p.b);
  return (
    <div className="flex flex-col gap-4">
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
      {pairs.map(({ a: ha, b: hb }) => (
        <Card key={`${ha.product}-${ha.case}`} title={`${titleCase(ha.product)} · ${ha.case}: headline at step ${ha.step}`} padded={false}>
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
                const diff = va !== null && vb !== null && vb !== undefined ? vb - va : null;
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
      <Overlay a={a} b={b} />
      <Movers a={a} b={b} />
    </div>
  );
}

function Overlay({ a, b }: { a: RunDetail; b: RunDetail }) {
  const common = a.files.filter((f) => f.kind === "aggregate" && b.files.some((g) => g.path === f.path));
  const [path, setPath] = useState(common[0]?.path ?? "");
  const file = common.find((f) => f.path === path) ?? common[0];
  const head = useOutput(a.run.id, file?.path ?? null, { limit: 1 });
  const columns = (head.data?.all_columns ?? []).filter((c) => !["Projection_Step", "Calendar_Month", "Policy_Month", "Scenario", "Modal_Factor"].includes(c));
  const [column, setColumn] = useState("");
  const chosen = column || columns.find((c) => c.includes("be_reserves")) || columns[0] || "";
  const sa = useSeries(a.run.id, file?.path ?? null, chosen ? ["Projection_Step", chosen] : []);
  const sb = useSeries(b.run.id, file?.path ?? null, chosen ? ["Projection_Step", chosen] : []);
  if (!common.length) return null;
  const x = (sa.data?.Projection_Step as number[]) ?? [];
  return (
    <Card
      title="Output by projection step"
      subtitle="A solid, B dashed; the difference in the third line"
      actions={
        <>
          {common.length > 1 && <Select className="h-8 w-56" value={file.path} onChange={setPath} options={common.map((f) => f.path)} />}
          <Select className="h-8 w-80" value={chosen} onChange={setColumn} options={columns.map((c): [string, string] => [c, columnLabel(c)])} />
        </>
      }
    >
      {sa.data && sb.data ? (
        <LineChart
          x={x}
          height={320}
          colors={["var(--chart-1)", "var(--chart-3)", "var(--chart-5)"]}
          series={[
            { name: `A · ${columnLabel(chosen)}`, values: sa.data[chosen] as number[] },
            { name: `B · ${columnLabel(chosen)}`, values: sb.data[chosen] as number[], dashed: true },
            { name: "B − A", values: (sa.data[chosen] as number[]).map((v, i) => ((sb.data![chosen] as number[])[i] ?? 0) - (v ?? 0)) },
          ]}
        />
      ) : (
        <Spinner />
      )}
    </Card>
  );
}

function Movers({ a, b }: { a: RunDetail; b: RunDetail }) {
  const common = a.files.filter((f) => f.kind === "seriatim" && b.files.some((g) => g.path === f.path));
  const [path, setPath] = useState(common[0]?.path ?? "");
  const file = common.find((f) => f.path === path) ?? common[0];
  const ta = useOutput(a.run.id, file?.path ?? null, { limit: 20000 });
  const tb = useOutput(b.run.id, file?.path ?? null, { limit: 20000 });
  const columns = (ta.data?.columns ?? []).filter((c) => c !== "Policy_Number" && c !== "Scenario" && ta.data?.dtypes[c] !== "text");
  const [column, setColumn] = useState("");
  const chosen = column || columns[0] || "";
  const movers = useMemo(() => {
    if (!ta.data || !tb.data || !chosen) return null;
    const key = (t: typeof ta.data) => t!.columns.indexOf("Policy_Number");
    const ia = ta.data.columns.indexOf(chosen);
    const ib = tb.data.columns.indexOf(chosen);
    const bMap = new Map(tb.data.rows.map((r) => [String(r[key(tb.data)]), r[ib] as number]));
    let totalA = 0;
    let totalB = 0;
    const rows = ta.data.rows
      .map((r) => {
        const id = String(r[key(ta.data)]);
        const va = (r[ia] as number) ?? 0;
        const vb = bMap.get(id);
        totalA += va;
        totalB += vb ?? 0;
        return { id, va, vb: vb ?? null, diff: vb === undefined ? null : vb - va };
      })
      .filter((r) => r.diff !== null)
      .sort((x, y) => Math.abs(y.diff!) - Math.abs(x.diff!));
    return { rows: rows.slice(0, 25), totalA, totalB, onlyA: ta.data.rows.length - rows.length, count: rows.length };
  }, [ta.data, tb.data, chosen]);
  if (!common.length) return null;
  return (
    <Card
      title="Policies that moved most"
      subtitle="Seriatim results joined on policy number; first 20,000 rows of each run"
      actions={
        <>
          {common.length > 1 && <Select className="h-8 w-56" value={file.path} onChange={setPath} options={common.map((f) => f.path)} />}
          <Select className="h-8 w-72" value={chosen} onChange={setColumn} options={columns.map((c): [string, string] => [c, columnLabel(c)])} />
        </>
      }
      padded={false}
    >
      {!movers ? (
        <Spinner />
      ) : (
        <>
          <div className="type-small flex gap-6 border-b border-border px-4 py-2 text-text-2">
            <span>Total A {fmtNumber(movers.totalA)}</span>
            <span>Total B {fmtNumber(movers.totalB)}</span>
            <span>B − A {fmtNumber(movers.totalB - movers.totalA)}</span>
            {movers.onlyA > 0 && <span>{movers.onlyA} policies only in A</span>}
          </div>
          {movers.rows.length ? (
            <table className="grid-table w-full">
              <thead>
                <tr>
                  <th>Policy</th>
                  <th className="num">A</th>
                  <th className="num">B</th>
                  <th className="num">B − A</th>
                </tr>
              </thead>
              <tbody>
                {movers.rows.map((r) => (
                  <tr key={r.id}>
                    <td className="font-medium">{r.id}</td>
                    <td className="num">{fmtNumber(r.va)}</td>
                    <td className="num">{fmtNumber(r.vb)}</td>
                    <td className={cn("num", r.diff! > 0 ? "text-pos" : r.diff! < 0 ? "text-neg" : "")}>{fmtNumber(r.diff)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <Notice className="m-3">No policy in common.</Notice>
          )}
        </>
      )}
    </Card>
  );
}
