import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileSpreadsheet, ListChecks, XCircle } from "lucide-react";
import { useMemo, useState } from "react";
import { post, useCatalog, useOutput, useRun, useRuns } from "@/api/client";
import type { AuditRecord, RunDetail } from "@/api/types";
import { DataGrid, initialGrid, type GridState } from "@/components/DataGrid";
import { Button, Card, Chip, Empty, Field, Notice, NumberInput, PageHeader, Segmented, Select, Spinner, Stat } from "@/components/ui";
import { cn, fmtSeconds, fmtTime, titleCase } from "@/lib/format";
import { useDraft, useStudio } from "@/store/studio";

const LIMIT = 50;

const SHEETS: [string, string][] = [
  ["Control", "Policy selector (cell B4), the overall check and the workbook's facts"],
  ["Checks", "Excel against AVK for the selected policy: seriatim results, key indices and every column"],
  ["Policy / Testbed", "The selected policy's kernel inputs as named cells; every testbed policy as read and prepared"],
  ["Parameters, Monthly, T <table>", "Product and run parameters, the scenario path, curves and every assumption table the kernel reads"],
  ["Proj <basis>", "The projection: one column per AVK column, one row per month, every cell a live formula"],
  ["AVK <basis> / Ref <basis>", "AVK's own values in the same cells, for the selected policy and the whole testbed"],
  ["AVK results", "The run's seriatim results for every testbed policy, reconciled with AVK"],
  ["Definitions", "Each column's definition, AVK formula, Excel formula, source line and the outputs it feeds"],
];

export function AuditScreen() {
  const { auditRun, setAuditRun, openRun } = useStudio();
  const runs = useRuns();
  const done = (runs.data?.runs ?? []).filter((r) => r.status === "completed");
  const id = auditRun && done.some((r) => r.id === auditRun) ? auditRun : openRun && done.some((r) => r.id === openRun) ? openRun : done[0]?.id ?? null;
  const detail = useRun(id);
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Audit workbook"
        subtitle="A formula-driven Excel workbook that recalculates AVK's projection for up to 50 model points, generated from the same compiled formulas as the kernel, checked cell by cell against AVK and reconciled with the run's own results."
        actions={<Select className="w-full max-w-[28rem]" value={id ?? ""} onChange={(v) => setAuditRun(v || null)} options={[["", done.length ? "Choose a completed run…" : "No completed run yet"], ...done.map((r): [string, string] => [r.id, `${r.label} · ${r.run_type} · ${fmtTime(r.created)}`])]} />}
      />
      {!id ? (
        <Card>
          <Empty icon={<FileSpreadsheet size={34} />} title="Run first">
            The workbook is written from a completed run, so it reconciles with exactly the results that run produced.
          </Empty>
        </Card>
      ) : !detail.data ? (
        <Spinner />
      ) : (
        <AuditBody key={id} detail={detail.data} />
      )}
    </div>
  );
}

function AuditBody({ detail }: { detail: RunDetail }) {
  const catalog = useCatalog();
  const draft = useDraft();
  const client = useQueryClient();
  const products = detail.run.products;
  const [product, setProduct] = useState(products[0]);
  const info = catalog.data?.[product];
  const seriatimFiles = detail.files.filter((f) => f.kind === "seriatim" && f.product === product);
  const cases = Array.from(new Set(seriatimFiles.map((f) => f.case ?? "Base")));
  const [caseName, setCaseName] = useState("Base");
  const file = seriatimFiles.find((f) => (f.case ?? "Base") === caseName) ?? seriatimFiles[0];
  const [basis, setBasis] = useState("");
  const [scenario, setScenario] = useState("");
  const [reference, setReference] = useState("auto");
  const [verify, setVerify] = useState<"offline" | "excel" | "none">("offline");
  const [mode, setMode] = useState<"pick" | "first">("pick");
  const [first, setFirst] = useState<number | null>(10);
  const [picked, setPicked] = useState<string[]>([]);
  const [grid, setGrid] = useState<GridState>(initialGrid(100));
  const page = useOutput(detail.run.id, file?.path ?? null, { ...grid, columns: undefined });
  const all = useOutput(detail.run.id, file?.path ?? null, { limit: 20000, columns: ["Policy_Number"] });
  const valued = useMemo(() => new Set((all.data?.rows ?? []).map((r) => String(r[0]))), [all.data]);
  const fromSelection = draft.selected.filter((p) => valued.has(p));
  const selected = new Set(picked);
  const valuation = detail.run.run_type === "Valuation" || detail.run.run_type === "Sensitivities";

  const toggle = (key: string, rows?: string[]) => {
    const next = new Set(picked);
    for (const item of rows ?? [key]) {
      if (item.startsWith("-")) next.delete(item.slice(1));
      else if (rows) next.add(item);
      else if (next.has(item)) next.delete(item);
      else next.add(item);
    }
    setPicked(Array.from(next).slice(0, LIMIT));
  };

  const generate = useMutation({
    mutationFn: () =>
      post<AuditRecord>(`/api/runs/${detail.run.id}/audit`, {
        policies: mode === "pick" ? picked : [],
        first: mode === "first" ? first : null,
        product,
        scenario: scenario || null,
        basis: basis || null,
        case: caseName === "Base" ? null : caseName,
        reference,
        verify,
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["run", detail.run.id] }),
  });

  return (
    <div className="flex flex-col gap-4">
      {!valuation && <Notice tone="warn">This is a {detail.run.run_type} run. The workbook projects its inputs on the valuation basis; the {detail.run.run_type} aggregation itself (stress combination, IFRS 17 grouping) is outside the workbook, so there is no seriatim reconciliation.</Notice>}
      <div className="grid grid-cols-1 gap-4 2xl:grid-cols-[minmax(0,1fr)_420px]">
        <Card
          title="Model points"
          subtitle={`Choose up to ${LIMIT} policies valued in this run. The workbook projects one at a time, switched by its selector, so its size does not grow with the testbed.`}
          actions={<Segmented label="How to choose policies" value={mode} onChange={setMode} options={[["pick", `Pick (${picked.length})`], ["first", "First N"]]} />}
          padded={false}
        >
          {mode === "first" ? (
            <div className="flex items-end gap-3 p-4">
              <Field label="The run's first N policies (1–50)">
                <NumberInput value={first} step={1} min={1} max={LIMIT} onChange={(v) => setFirst(v === null ? null : Math.min(LIMIT, Math.max(1, Math.round(v))))} />
              </Field>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
                <Button size="sm" disabled={!fromSelection.length} onClick={() => setPicked(fromSelection.slice(0, LIMIT))} title="The policies selected on Model points that this run valued">
                  Use Model points selection ({fromSelection.length})
                </Button>
                <Button size="sm" variant="ghost" disabled={!picked.length} onClick={() => setPicked([])}>
                  Clear
                </Button>
                {picked.length >= LIMIT && <Chip status="stopped">limit of {LIMIT} reached</Chip>}
                <div className="type-caption ml-auto max-w-[50%] truncate font-normal text-text-2" title={picked.join(", ")}>
                  {picked.join(", ")}
                </div>
              </div>
              {file ? <DataGrid page={page.data} state={grid} onState={setGrid} loading={page.isFetching} selectable selected={selected} onToggle={toggle} keyColumn="Policy_Number" height="42vh" /> : <Notice className="m-3">No seriatim output for {product} in this run.</Notice>}
            </>
          )}
        </Card>
        <Card title="Workbook" subtitle="One product, one scenario and one case per workbook">
          <div className="flex flex-col gap-3">
            {products.length > 1 && (
              <Field label="Product">
                <Select value={product} onChange={(v) => { setProduct(v); setPicked([]); }} options={products.map((p): [string, string] => [p, titleCase(p)])} />
              </Field>
            )}
            <Field label="Case" hint="A sensitivity case's shocks become the workbook's run parameters">
              <Select value={caseName} onChange={setCaseName} options={cases.length ? cases : ["Base"]} />
            </Field>
            <Field label="Bases" hint="One basis keeps the workbook smaller: the shared columns and whatever that basis reads stay in">
              <Select value={basis} onChange={setBasis} options={[["", "Every basis"], ...(info?.bases ?? []).map((b): [string, string] => [b, b])]} />
            </Field>
            <Field label="Scenario id" hint="Blank: the run's first scenario path">
              <input className="h-9 rounded-md border border-border bg-surface px-2.5" value={scenario} onChange={(e) => setScenario(e.target.value)} placeholder="first" />
            </Field>
            <Field label="AVK values stored for the checks">
              <Select
                value={reference}
                onChange={setReference}
                options={[
                  ["auto", "Every column while it fits (recommended)"],
                  ["all", "Every column"],
                  ["outputs", "Output columns only"],
                  ["none", "None (formulas only)"],
                ]}
              />
            </Field>
            <Field label="Verification after writing">
              <Segmented label="Verify with" value={verify} onChange={setVerify} options={[["offline", "AVK evaluator"], ["excel", "Microsoft Excel"], ["none", "None"]]} />
            </Field>
            <div className="type-caption font-normal text-text-2">
              {verify === "offline" ? "AVK recalculates every formula of the written workbook itself, for every testbed policy, and compares each column with the kernel." : verify === "excel" ? "Excel opens the workbook, selects each policy, recalculates and reads the Checks sheet (Windows with Excel installed)." : "Write the workbook only."}
            </div>
            {generate.error && <Notice tone="error">{(generate.error as Error).message}</Notice>}
            <Button variant="primary" icon={<FileSpreadsheet size={15} />} busy={generate.isPending} disabled={mode === "pick" ? !picked.length : !first} onClick={() => generate.mutate()}>
              Generate audit workbook
            </Button>
          </div>
        </Card>
      </div>
      <History detail={detail} />
      <Card title="What the workbook holds" subtitle="Formulas are translated from AVK's compiled formula tree, never written by hand, so a change to a product reaches the workbook the next time it is generated">
        <div className="grid grid-cols-1 gap-x-8 gap-y-2 lg:grid-cols-2">
          {SHEETS.map(([sheet, text]) => (
            <div key={sheet} className="type-small">
              <span className="font-semibold">{sheet}</span> <span className="text-text-2">{text}</span>
            </div>
          ))}
        </div>
        <div className="type-small mt-3 text-text-2">
          Check rule per column and month: |Excel − AVK| ≤ 1e-9 × |AVK| + 1e-12 × scale, where scale is the largest AVK value of the column and of the columns its formula reads. Excel and AVK both use IEEE double precision in the same evaluation order.
        </div>
      </Card>
    </div>
  );
}

function History({ detail }: { detail: RunDetail }) {
  if (!detail.audits.length) return null;
  return (
    <Card title="Workbooks for this run" padded={false}>
      <div className="flex flex-col divide-y divide-border">
        {detail.audits.map((a) => (
          <AuditItem key={a.id} audit={a} run={detail.run.id} />
        ))}
      </div>
    </Card>
  );
}

function AuditItem({ audit, run }: { audit: AuditRecord; run: string }) {
  const [open, setOpen] = useState(false);
  const r = audit.result;
  const v = r?.verification;
  const busy = audit.status === "queued" || audit.status === "running";
  return (
    <div className="p-4">
      <div className="flex flex-wrap items-center gap-3">
        <FileSpreadsheet size={18} className="text-accent" />
        <div className="min-w-0 flex-1">
          <div className="font-semibold">{audit.file.split("/").pop()}</div>
          <div className="type-caption font-normal text-text-2">
            {fmtTime(audit.created)} · {audit.request.policies.length ? `${audit.request.policies.length} policies` : `first ${audit.request.first}`} · {audit.request.case ?? "Base"} · {audit.request.basis ?? "every basis"} · {audit.note}
          </div>
        </div>
        <Chip status={audit.status}>{busy ? `${audit.stage || audit.status} ${fmtSeconds(audit.seconds ?? 0)}` : audit.status}</Chip>
        {v && <Chip status={v.ok ? "PASS" : "FAIL"}>{v.ok ? "verified PASS" : "verification FAIL"}</Chip>}
        {r && (
          <a className="inline-flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[13px] font-medium text-on-accent hover:brightness-110" href={`/api/runs/${run}/download?path=${encodeURIComponent(audit.file)}`}>
            <Download size={14} /> Download .xlsx
          </a>
        )}
        {v && (
          <Button size="sm" variant="ghost" icon={<ListChecks size={14} />} onClick={() => setOpen(!open)}>
            {open ? "Hide checks" : "Checks"}
          </Button>
        )}
      </div>
      {audit.status === "failed" && <Notice tone="error" className="mt-3">{audit.error}</Notice>}
      {r && (
        <div className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-5">
          <Stat label="Testbed" value={`${r.policies} policies`} sub={`scenario ${r.scenario} of ${r.scenario_count}`} />
          <Stat label="Projection" value={`${r.columns} × ${r.months}`} sub="columns × months" />
          <Stat label="Live formulas" value={r.formulas.toLocaleString()} />
          <Stat label="AVK reference" value={r.reference_mode} sub={`${r.reference_columns} columns stored`} />
          <Stat label="Reconciled with" value={r.reconciled_with ? "run seriatim" : "–"} sub={r.reconciled_with?.split(/[\\/]/).pop() ?? "no run file"} />
        </div>
      )}
      {open && v && (
        <div className="mt-3 overflow-hidden rounded-lg border border-border">
          <div className="type-small flex items-center gap-2 border-b border-border bg-surface-2 px-3 py-2">
            {v.ok ? <CheckCircle2 size={15} className="text-pos" /> : <XCircle size={15} className="text-neg" />}
            {v.engine}: {v.results.length} policies in {v.seconds.toFixed(1)} s
          </div>
          <table className="grid-table w-full">
            <thead>
              <tr>
                <th>Policy</th>
                <th>Status</th>
                <th className="num">Checks</th>
                <th>Workbook says</th>
                <th className="num">Largest error / tolerance</th>
                <th>In</th>
              </tr>
            </thead>
            <tbody>
              {v.results.map((row) => (
                <tr key={row.policy} className={cn(row.status !== "PASS" && "bg-neg-soft")}>
                  <td className="font-medium">{row.policy}</td>
                  <td>
                    <Chip status={row.status}>{row.status}</Chip>
                  </td>
                  <td className="num">{row.checks}</td>
                  <td>{row.workbook_status ?? "–"}</td>
                  <td className="num">{row.largest === null ? "–" : row.largest.toPrecision(3)}</td>
                  <td>{row.largest_check}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {v.results.some((x) => x.failures.length) && (
            <div className="p-3">
              <div className="type-caption mb-1 text-neg">Failures</div>
              {v.results.flatMap((x) => x.failures.map((f) => ({ ...f, policy: x.policy }))).slice(0, 100).map((f, i) => (
                <div key={i} className="type-small font-mono">
                  {f.policy} · {f.check} · {f.basis} · {f.error === null ? "inf" : f.error.toPrecision(3)} · first {f.first}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
