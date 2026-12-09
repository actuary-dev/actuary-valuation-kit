import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Copy, Download, FileSpreadsheet, GitCompare, Pencil, Search, Square, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { request, useCatalog, useOutput, useRun, useRuns, useSeries } from "@/api/client";
import type { OutputFile, RunDetail, RunMeta } from "@/api/types";
import { DataGrid, initialGrid, type GridState } from "@/components/DataGrid";
import { Bars, LineChart } from "@/components/LineChart";
import { Button, Card, Chip, Empty, Input, Notice, PageHeader, Segmented, Select, Spinner, Stat } from "@/components/ui";
import { cn, columnLabel, fmtBytes, fmtCompact, fmtNumber, fmtPct, fmtSeconds, fmtTime, titleCase } from "@/lib/format";
import { navigate } from "@/shell/router";
import { fromSetup, useStudio } from "@/store/studio";

export function ResultsScreen() {
  const { openRun, setOpenRun, workspace } = useStudio();
  const runs = useRuns();
  const [all, setAll] = useState(false);
  const list = (runs.data?.runs ?? []).filter((r) => all || !workspace || r.workspace === workspace);
  const active = openRun && runs.data?.runs.some((r) => r.id === openRun) ? openRun : list[0]?.id ?? null;
  return (
    <div className="grid h-full grid-cols-1 gap-4 xl:grid-cols-[var(--list-width)_minmax(0,1fr)]">
      <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface">
        <div className="flex items-center gap-2 border-b border-border px-3 py-2.5">
          <span className="type-subhead flex-1">Runs</span>
          <Segmented value={all ? "all" : "ws"} onChange={(v) => setAll(v === "all")} options={[["ws", "This workspace"], ["all", "All"]]} />
        </div>
        <div className="scroll-thin min-h-0 flex-1 overflow-auto p-2">
          {list.map((r) => (
            <RunItem key={r.id} run={r} active={r.id === active} onClick={() => setOpenRun(r.id)} />
          ))}
          {!list.length && <div className="type-small p-3 text-text-2">No runs yet.</div>}
        </div>
      </div>
      <div className="min-w-0">{active ? <RunView key={active} id={active} /> : <Empty icon={<BarChart3 size={34} />} title="No run selected">Press Run in the top bar to value the current setup.</Empty>}</div>
    </div>
  );
}

function RunItem({ run, active, onClick }: { run: RunMeta; active: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} className={cn("mb-1 flex w-full flex-col gap-1 rounded-md px-2.5 py-2 text-left hover:bg-surface-2", active && "bg-accent-soft")}>
      <div className="flex items-center gap-2">
        <span className={cn("min-w-0 flex-1 truncate text-[13px] font-semibold", active && "text-accent-text")}>{run.label}</span>
        <Chip status={run.status}>{run.status === "running" ? run.stage || "running" : run.status}</Chip>
      </div>
      <div className="type-caption font-normal text-text-2">
        {run.run_type} · {run.products.map(titleCase).join(", ")} · {run.valuation_date}
      </div>
      <div className="type-caption font-normal text-text-3">
        {fmtTime(run.created)}
        {run.seconds ? ` · ${fmtSeconds(run.seconds)}` : ""}
        {run.changes ? ` · ${run.changes} change${run.changes === 1 ? "" : "s"}` : " · base run file"}
      </div>
    </button>
  );
}

function RunView({ id }: { id: string }) {
  const detail = useRun(id);
  const client = useQueryClient();
  const { loadDraft, setOpenRun, setCompare, compare, setAuditRun } = useStudio();
  const [tab, setTab] = useState<"overview" | "charts" | "tables" | "provenance" | "logs">("overview");
  const stop = useMutation({ mutationFn: () => request(`/api/runs/${id}/stop`, { method: "POST" }), onSuccess: () => client.invalidateQueries({ queryKey: ["run", id] }) });
  const remove = useMutation({
    mutationFn: () => request(`/api/runs/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setOpenRun(null);
      client.invalidateQueries({ queryKey: ["runs"] });
    },
  });
  const rename = useMutation({
    mutationFn: (label: string) => request(`/api/runs/${id}`, { method: "PATCH", body: JSON.stringify({ label }) }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["run", id] });
      client.invalidateQueries({ queryKey: ["runs"] });
    },
  });
  useEffect(() => {
    if (detail.data && detail.data.run.status !== "running" && detail.data.run.status !== "queued") client.invalidateQueries({ queryKey: ["runs"] });
  }, [detail.data?.run.status]); // eslint-disable-line react-hooks/exhaustive-deps
  if (detail.isLoading || !detail.data) return <Spinner />;
  const { run } = detail.data;
  const busy = run.status === "running" || run.status === "queued";
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={
          <span className="inline-flex items-center gap-3">
            {run.label}
            <button className="text-text-3 hover:text-text" onClick={() => { const label = prompt("Run label", run.label); if (label) rename.mutate(label); }} aria-label="Rename">
              <Pencil size={15} />
            </button>
          </span>
        }
        subtitle={`${run.run_type} · ${run.products.map(titleCase).join(", ")} · valued ${run.valuation_date} · from ${run.run_file} · ${fmtTime(run.created)}${run.seconds ? ` · ${fmtSeconds(run.seconds)}` : ""}`}
        actions={
          <>
            <Chip status={run.status}>{busy ? `${run.stage || run.status} ${fmtSeconds(run.seconds)}` : run.status}</Chip>
            {busy && (
              <Button variant="danger" icon={<Square size={13} />} onClick={() => stop.mutate()} busy={stop.isPending}>
                Stop
              </Button>
            )}
            <Button
              icon={<Copy size={14} />}
              title="Open this run's setup in the editor to change it and run again"
              onClick={() => {
                loadDraft(run.workspace, run.run_file, fromSetup(detail.data!.setup));
                navigate("setup");
              }}
            >
              Edit and rerun
            </Button>
            <Button icon={<GitCompare size={14} />} disabled={run.status !== "completed"} onClick={() => { setCompare([compare[0] && compare[0] !== id ? compare[0] : null, id]); navigate("compare"); }}>
              Compare
            </Button>
            <Button variant="primary" icon={<FileSpreadsheet size={14} />} disabled={run.status !== "completed"} onClick={() => { setAuditRun(id); navigate("audit"); }}>
              Audit workbook
            </Button>
            <Button variant="ghost" icon={<Trash2 size={14} />} disabled={busy} onClick={() => confirm(`Delete run "${run.label}" with its outputs and audit workbooks? This cannot be undone.`) && remove.mutate()} aria-label="Delete run" />
          </>
        }
      />
      {run.status === "failed" && (
        <Notice tone="error">
          <div className="font-mono text-[12px] whitespace-pre-wrap">{run.error}</div>
        </Notice>
      )}
      {run.status === "interrupted" && <Notice tone="warn">The studio stopped while this run was in progress. Rerun it with Edit and rerun.</Notice>}
      {busy ? (
        <Progress detail={detail.data} />
      ) : (
        <>
          <Segmented
            value={tab}
            onChange={setTab}
            options={[
              ["overview", "Overview"],
              ["charts", "Charts"],
              ["tables", `Tables (${detail.data.files.filter((f) => f.kind !== "record").length})`],
              ["provenance", "Changes and provenance"],
              ["logs", "Logs"],
            ]}
          />
          {tab === "overview" && <Overview detail={detail.data} />}
          {tab === "charts" && <Charts detail={detail.data} />}
          {tab === "tables" && <Tables detail={detail.data} />}
          {tab === "provenance" && <Provenance detail={detail.data} />}
          {tab === "logs" && <Logs id={id} />}
        </>
      )}
    </div>
  );
}

const STAGES = ["queued", "starting", "validating", "projecting", "completed"];

function Progress({ detail }: { detail: RunDetail }) {
  const stage = detail.run.status === "queued" ? "queued" : detail.run.stage || "starting";
  const at = Math.max(0, STAGES.indexOf(stage));
  return (
    <Card title="Running" subtitle="Validation, then projection in fixed blocks of 1,024 policies, then the output files">
      <div className="flex items-center gap-2">
        {STAGES.map((name, i) => (
          <div key={name} className="flex flex-1 items-center gap-2">
            <div className={cn("grid size-6 place-items-center rounded-full text-[11px] font-semibold", i < at ? "bg-pos text-white" : i === at ? "animate-pulse bg-accent text-on-accent" : "bg-surface-2 text-text-3")}>{i + 1}</div>
            <span className={cn("type-small", i === at ? "font-semibold" : "text-text-2")}>{name}</span>
            {i < STAGES.length - 1 && <div className="h-px flex-1 bg-border" />}
          </div>
        ))}
      </div>
      <div className="type-small mt-3 text-text-2">Elapsed {fmtSeconds(detail.run.seconds) || "0 s"}. A product is compiled once and then loaded from the cache.</div>
      <div className="mt-3">
        <Logs id={detail.run.id} live />
      </div>
    </Card>
  );
}

function Overview({ detail }: { detail: RunDetail }) {
  const catalog = useCatalog();
  const impact = detail.files.find((f) => f.kind === "impact");
  const ifrs17 =
    detail.files.find((f) => f.kind === "rollforward" && !f.path.includes("/")) ??
    detail.files.find((f) => f.kind === "ifrs17_group" && !f.path.includes("/"));
  const byProduct = new Map<string, typeof detail.headline>();
  detail.headline.forEach((h) => byProduct.set(h.product, [...(byProduct.get(h.product) ?? []), h]));
  return (
    <div className="flex flex-col gap-4">
      {detail.run.notes.length > 0 && (
        <Notice>
          {detail.run.notes.map((n) => (
            <div key={n}>{n}</div>
          ))}
        </Notice>
      )}
      {Array.from(byProduct.entries()).map(([product, items]) => {
        const base = items.find((h) => h.case === "Base") ?? items[0];
        const outputs = new Map((catalog.data?.[product]?.outputs ?? []).map((o) => [o.name, o]));
        return (
          <Card key={product} title={`${titleCase(product)}: headline at projection step ${base.step}`} subtitle={`${base.case}${base.scenarios > 1 ? ` · mean over ${base.scenarios} scenarios` : ""}. Book ratios (_pp) are held amounts over eligible lives, not sums.`}>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 2xl:grid-cols-5">
              {Object.entries(base.values).map(([metric, value]) => (
                <div key={metric} title={outputs.get(metric)?.definition}>
                  <Stat label={columnLabel(metric)} value={fmtCompact(value)} sub={fmtNumber(value)} />
                </div>
              ))}
            </div>
          </Card>
        );
      })}
      {impact && <ImpactCard run={detail.run.id} file={impact} />}
      {ifrs17 && <Ifrs17Card run={detail.run.id} file={ifrs17} />}
      {!detail.headline.length && !impact && <Notice>No headline figures for this run type; see Tables.</Notice>}
      {detail.changes.length > 0 && <ChangesCard detail={detail} />}
    </div>
  );
}

function ImpactCard({ run, file }: { run: string; file: OutputFile }) {
  const table = useOutput(run, file.path, { limit: 500 });
  const [metric, setMetric] = useState<string>("");
  if (!table.data) return <Spinner />;
  const cols = table.data.columns;
  const metrics = cols.filter((c) => !["Product", "Case"].includes(c) && !c.endsWith("_change") && !c.endsWith("_change_pct"));
  const chosen = metric || metrics[0];
  const rows = table.data.rows;
  const ci = cols.indexOf("Case");
  const pi = cols.indexOf("Product");
  const change = cols.indexOf(`${chosen}_change`);
  const pct = cols.indexOf(`${chosen}_change_pct`);
  const value = cols.indexOf(chosen);
  return (
    <Card title="Case impacts" subtitle="Each case against the base, at the product's impact step" actions={<Select className="h-8 w-72" value={chosen} onChange={setMetric} options={metrics.map((m): [string, string] => [m, columnLabel(m)])} />}>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <table className="grid-table w-full">
          <thead>
            <tr>
              <th>Product</th>
              <th>Case</th>
              <th className="num">Value</th>
              <th className="num">Change</th>
              <th className="num">Change %</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td>{String(r[pi])}</td>
                <td className="font-medium">{String(r[ci])}</td>
                <td className="num">{fmtNumber(r[value])}</td>
                <td className={cn("num", Number(r[change]) > 0 ? "text-pos" : Number(r[change]) < 0 ? "text-neg" : "")}>{change >= 0 ? fmtNumber(r[change]) : "–"}</td>
                <td className="num">{pct >= 0 ? fmtPct(r[pct] as number) : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <Bars items={rows.filter((r) => r[ci] !== "Base").map((r) => ({ label: `${r[pi]} · ${r[ci]}`, value: change >= 0 ? (r[change] as number) : null }))} format={(v) => fmtCompact(v)} />
      </div>
    </Card>
  );
}

const IFRS17_COLUMNS: Record<string, string[]> = {
  rollforward: ["csm_opening", "csm_new_business", "csm_interest", "csm_experience", "csm_assumptions", "csm_release", "csm_closing", "loss_component_closing", "bel_current", "ra_current"],
  ifrs17_group: ["policies", "bel_current", "ra_current", "fulfilment_cashflow", "csm_at_recognition", "loss_component", "csm_interest", "bel_locked", "ra_locked"],
};

function Ifrs17Card({ run, file }: { run: string; file: OutputFile }) {
  const table = useOutput(run, file.path, { limit: 500 });
  if (!table.data) return <Spinner />;
  const cols = table.data.columns;
  const keys = ["Product", "portfolio", "cohort", "profitability"].filter((c) => cols.includes(c));
  const values = (IFRS17_COLUMNS[file.kind] ?? []).filter((c) => cols.includes(c));
  const rows = table.data.rows;
  const totals = values.map((c) => rows.reduce((sum, r) => sum + (Number(r[cols.indexOf(c)]) || 0), 0));
  const title = file.kind === "rollforward" ? "IFRS 17: CSM and loss component roll-forward" : "IFRS 17: measurement by group of contracts";
  return (
    <Card title={title} subtitle={`${file.path} · ${rows.length} groups; every column is in Tables`} padded={false}>
      <div className="scroll-thin overflow-x-auto">
        <table className="grid-table w-full">
          <thead>
            <tr>
              {keys.map((c) => (
                <th key={c}>{columnLabel(c)}</th>
              ))}
              {values.map((c) => (
                <th key={c} className="num">
                  {columnLabel(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {keys.map((c) => (
                  <td key={c}>{String(r[cols.indexOf(c)] ?? "")}</td>
                ))}
                {values.map((c) => (
                  <td key={c} className="num">
                    {fmtNumber(r[cols.indexOf(c)])}
                  </td>
                ))}
              </tr>
            ))}
            <tr className="font-semibold">
              <td colSpan={keys.length}>Total</td>
              {totals.map((t, i) => (
                <td key={values[i]} className="num">
                  {fmtNumber(t)}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ChangesCard({ detail }: { detail: RunDetail }) {
  return (
    <Card title="What this run changed" subtitle={`Against ${detail.run.run_file} in workspace ${detail.run.workspace}`} padded={false}>
      <table className="grid-table w-full">
        <thead>
          <tr>
            <th>Kind</th>
            <th>Name</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          {detail.changes.map((c, i) => (
            <tr key={i}>
              <td>
                <Chip>{c.kind}</Chip>
              </td>
              <td className="font-medium">{c.name}</td>
              <td className="max-w-[40rem] truncate font-mono text-[12px]" title={c.detail}>
                {c.detail}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Charts({ detail }: { detail: RunDetail }) {
  const aggregates = detail.files.filter((f) => f.kind === "aggregate");
  const [path, setPath] = useState(aggregates[0]?.path ?? "");
  const file = aggregates.find((f) => f.path === path) ?? aggregates[0];
  const head = useOutput(detail.run.id, file?.path ?? null, { limit: 1 });
  const catalog = useCatalog();
  const product = file?.product ? catalog.data?.[file.product] : undefined;
  const numeric = (head.data?.all_columns ?? []).filter((c) => !["Projection_Step", "Calendar_Month", "Policy_Month", "Scenario", "Modal_Factor"].includes(c));
  const defaults = (product?.headline_metrics ?? []).filter((m) => numeric.includes(m) && !m.endsWith("_pp_reserving")).slice(0, 3);
  const [columns, setColumns] = useState<string[]>([]);
  const chosen = columns.length ? columns : defaults.length ? defaults : numeric.slice(0, 2);
  const [query, setQuery] = useState("");
  const series = useSeries(detail.run.id, file?.path ?? null, ["Projection_Step", ...(head.data?.all_columns.includes("Scenario") ? ["Scenario"] : []), ...chosen]);
  const data = useMemo(() => {
    if (!series.data) return null;
    const steps = series.data.Projection_Step as number[];
    const scenario = series.data.Scenario;
    const keep = steps.map((_, i) => !scenario || scenario[i] === scenario[0]);
    return {
      x: steps.filter((_, i) => keep[i]),
      series: chosen.map((c) => ({ name: columnLabel(c), values: ((series.data![c] as (number | null)[]) ?? []).filter((_, i) => keep[i]) })),
      firstScenario: scenario ? scenario[0] : null,
    };
  }, [series.data, chosen]);
  if (!aggregates.length) return <Notice>No aggregate output in this run.</Notice>;
  const outputs = new Map((product?.outputs ?? []).map((o) => [o.name, o]));
  const toggle = (c: string) => setColumns(chosen.includes(c) ? chosen.filter((x) => x !== c) : [...chosen, c].slice(-8));
  return (
    <div className="grid grid-cols-1 gap-4 2xl:grid-cols-[minmax(0,1fr)_320px]">
      <Card title="By projection step" subtitle={`Step 1 is the reported valuation-date row.${data?.firstScenario !== null && data?.firstScenario !== undefined ? ` Scenario ${data.firstScenario}.` : ""}`} actions={aggregates.length > 1 ? <Select className="h-8 w-72" value={file.path} onChange={setPath} options={aggregates.map((f): [string, string] => [f.path, `${titleCase(f.product ?? "")} · ${f.case ?? "Base"}`])} /> : undefined}>
        {data ? <LineChart x={data.x} series={data.series} height={340} /> : <Spinner />}
      </Card>
      <Card title="Columns" padded={false}>
        <div className="border-b border-border p-2">
          <div className="relative">
            <Search size={14} className="absolute top-2.5 left-2.5 text-text-3" />
            <Input className="h-8 pl-8" placeholder="Find a column" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
        </div>
        <div className="scroll-thin max-h-[420px] overflow-auto p-1">
          {numeric
            .filter((c) => !query || c.toLowerCase().includes(query.toLowerCase()))
            .map((c) => (
              <label key={c} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 hover:bg-surface-2" title={outputs.get(c)?.definition}>
                <input type="checkbox" checked={chosen.includes(c)} onChange={() => toggle(c)} />
                <span className="truncate text-[12px]">{c}</span>
              </label>
            ))}
        </div>
      </Card>
    </div>
  );
}

function Tables({ detail }: { detail: RunDetail }) {
  const files = detail.files.filter((f) => f.kind !== "record");
  const [path, setPath] = useState(files[0]?.path ?? "");
  const file = files.find((f) => f.path === path) ?? files[0];
  const [grid, setGrid] = useState<GridState>(initialGrid(200));
  const page = useOutput(detail.run.id, file?.path ?? null, grid);
  const catalog = useCatalog();
  const outputs = new Map((file?.product ? catalog.data?.[file.product]?.outputs ?? [] : []).map((o) => [o.name, o]));
  if (!file) return <Notice>No output files.</Notice>;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
      <div className="flex flex-col gap-1">
        {files.map((f) => (
          <button key={f.path} onClick={() => { setPath(f.path); setGrid(initialGrid(200)); }} className={cn("rounded-md px-3 py-2 text-left hover:bg-surface-2", f.path === file.path && "bg-accent-soft text-accent-text")}>
            <div className="truncate text-[13px] font-medium" title={f.path}>
              {f.path}
            </div>
            <div className="type-caption font-normal text-text-2">
              {f.kind.replace("_", " ")} · {fmtBytes(f.size)}
            </div>
          </button>
        ))}
      </div>
      <div className="min-w-0 overflow-hidden rounded-xl border border-border bg-surface">
        <DataGrid
          page={page.data}
          state={grid}
          onState={setGrid}
          loading={page.isFetching}
          height="calc(100vh - 340px)"
          columnTitle={(c) => outputs.get(c)?.definition}
          toolbar={
            <a className="type-small inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-surface-2" href={`/api/runs/${detail.run.id}/download?path=${encodeURIComponent(`output/${file.path}`)}`}>
              <Download size={13} /> Download
            </a>
          }
        />
      </div>
    </div>
  );
}

function Provenance({ detail }: { detail: RunDetail }) {
  const record = (detail.record ?? {}) as Record<string, unknown>;
  const inputs = Object.values((record.inputs as Record<string, { path: string; sha256: string }>) ?? {});
  const kernels = (record.kernel_identities as Record<string, string>) ?? {};
  const timings = (record.timings as Record<string, number>) ?? {};
  return (
    <div className="flex flex-col gap-4">
      {detail.changes.length > 0 ? <ChangesCard detail={detail} /> : <Notice>The run used the base run file unchanged.</Notice>}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card title="Engine">
          <dl className="type-small grid grid-cols-[8rem_1fr] gap-y-1.5">
            <dt className="text-text-2">AVK version</dt>
            <dd>{String(record.engine_version ?? "")}</dd>
            <dt className="text-text-2">Started</dt>
            <dd>{fmtTime(String(record.started_at ?? ""))}</dd>
            <dt className="text-text-2">Finished</dt>
            <dd>{fmtTime(String(record.finished_at ?? ""))}</dd>
            {Object.entries(kernels).map(([code, identity]) => (
              <div key={code} className="contents">
                <dt className="text-text-2">Kernel {code}</dt>
                <dd className="truncate font-mono text-[11px]" title={identity}>
                  {identity}
                </dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card title="Timings (seconds)">
          <dl className="type-small grid grid-cols-[1fr_auto] gap-y-1">
            {Object.entries(timings).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-text-2">{k}</dt>
                <dd className="text-right">{v.toFixed(2)}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card title="Files">
          <div className="flex flex-col gap-1.5">
            {["run.json", "setup.json", "changes.json", "output/run_record.json"].map((f) => (
              <a key={f} className="type-small inline-flex items-center gap-2 text-accent-text hover:underline" href={`/api/runs/${detail.run.id}/download?path=${encodeURIComponent(f)}`}>
                <Download size={13} /> {f}
              </a>
            ))}
          </div>
        </Card>
      </div>
      <Card title={`Input fingerprints (${inputs.length})`} subtitle="SHA-256 of every file the run read, as recorded by AVK; the audit workbook's ReadMe records the same" padded={false}>
        <div className="scroll-thin max-h-[40vh] overflow-auto">
          <table className="grid-table w-full">
            <thead>
              <tr>
                <th>File</th>
                <th>SHA-256</th>
              </tr>
            </thead>
            <tbody>
              {inputs.map((i) => (
                <tr key={i.path}>
                  <td className="max-w-[36rem] truncate font-mono text-[12px]" title={i.path}>
                    {i.path}
                  </td>
                  <td className="font-mono text-[11px] text-text-2">{i.sha256}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function Logs({ id, live }: { id: string; live?: boolean }) {
  const [data, setData] = useState<{ logs: { name: string; text: string }[] } | null>(null);
  useEffect(() => {
    let stop = false;
    const load = () => request<{ logs: { name: string; text: string }[] }>(`/api/runs/${id}/log`).then((d) => !stop && setData(d));
    load();
    const timer = live ? setInterval(load, 1500) : undefined;
    return () => {
      stop = true;
      if (timer) clearInterval(timer);
    };
  }, [id, live]);
  if (!data) return <Spinner />;
  if (!data.logs.length) return <div className="type-small text-text-2">No log output yet.</div>;
  return (
    <div className="flex flex-col gap-3">
      {data.logs.map((l) => (
        <div key={l.name}>
          <div className="type-caption mb-1 text-text-2">{l.name}</div>
          <pre className="scroll-thin max-h-80 overflow-auto rounded-lg bg-surface-2 p-3 font-mono text-[12px] leading-5 whitespace-pre-wrap">{l.text}</pre>
        </div>
      ))}
    </div>
  );
}
