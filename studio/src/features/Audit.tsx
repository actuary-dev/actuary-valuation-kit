import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, FileSpreadsheet, ListChecks, XCircle } from "lucide-react";
import { useMemo, useState } from "react";
import { post, useCatalog, useOutput, useRun, useRuns } from "@/api/client";
import type { AuditRecord, RunDetail } from "@/api/types";
import { DataGrid, initialGrid, type GridState } from "@/components/DataGrid";
import { Button, Card, Chip, Empty, Field, Input, Notice, NumberInput, PageHeader, Segmented, Select, Spinner, Stat, StatusChip, Unread } from "@/components/ui";
import { cn, fmtSeconds, fmtTime, NONE, runTypeLabel } from "@/lib/format";
import { basisLabel, caseLabel, productLabel } from "@/lib/labels";
import { active, stageLabel } from "@/lib/status";
import { useDraft, useStudio } from "@/store/studio";

const LIMIT = 50;

const SHEETS: [string, string][] = [
  ["Control", "Policy selector (cell B4), the overall check and the workbook's facts"],
  ["Checks", "Excel against AVK for the selected policy: policy results, key rows and every column"],
  ["Policy and Testbed", "The inputs of the selected policy as named cells, and every chosen policy as read and prepared"],
  ["Parameters, Monthly and one sheet per table", "Product and run parameters, the scenario path, curves and every assumption table that is read"],
  ["Proj, one per basis", "The projection: one column per AVK column, one row per month, every cell a live formula"],
  ["AVK and Ref, one per basis", "AVK's own values in the same cells, for the selected policy and for every chosen policy"],
  ["AVK results", "The policy results of the run for every chosen policy, reconciled with AVK"],
  ["Definitions", "Each column's definition, AVK formula, Excel formula, source line and the outputs it feeds"],
];

export function AuditScreen() {
  const { auditRun, setAuditRun, openRun, workspace } = useStudio();
  const runs = useRuns();
  const done = (runs.data?.runs ?? []).filter((r) => r.status === "completed");
  const id = auditRun && done.some((r) => r.id === auditRun) ? auditRun : openRun && done.some((r) => r.id === openRun) ? openRun : (done.find((r) => r.workspace === workspace) ?? done[0])?.id ?? null;
  const detail = useRun(id);
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Audit workbook"
        subtitle="An Excel workbook of live formulas that recalculates the projection for up to 50 policies. It is written from the same formulas as the engine, checked against it cell by cell and reconciled with the results of the run."
        actions={<Select label="Run" className="w-[26rem] max-w-full" value={id ?? ""} onChange={(v) => setAuditRun(v || null)} options={[["", done.length ? "Choose a completed run" : runs.isSuccess ? "No completed run yet" : "Loading the runs"], ...done.map((r): [string, string] => [r.id, `${r.label} · ${runTypeLabel(r.run_type)} · ${fmtTime(r.created)}`])]} />}
      />
      {!runs.data ? (
        runs.error ? <Unread what="The list of runs" error={runs.error} retry={runs.refetch} busy={runs.isFetching} /> : <Spinner label="Loading the runs" />
      ) : !id ? (
        <Card>
          <Empty icon={<FileSpreadsheet size={30} />} title="No completed run yet">
            The workbook is written from a completed run, so that it reconciles with exactly the results of that run. Press Check and run in the top bar first.
          </Empty>
        </Card>
      ) : !detail.data ? (
        detail.error ? <Unread what="This run" error={detail.error} retry={detail.refetch} busy={detail.isFetching} /> : <Spinner label="Loading the run" />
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
  // A stress run names its one result after itself: that is no case of the run.
  const cases = Array.from(new Set(seriatimFiles.map((f) => f.case ?? "Base")));
  const own = (name: string) => name === "Base" || name === detail.run.run_type;
  const [picks, setCaseName] = useState("Base");
  // Another product may not have the chosen case: the one shown is always the one written.
  const caseName = cases.includes(picks) ? picks : cases[0] ?? "Base";
  const file = seriatimFiles.find((f) => (f.case ?? "Base") === caseName);
  const [basis, setBasis] = useState("");
  const [scenario, setScenario] = useState("");
  const [reference, setReference] = useState("auto");
  const [verify, setVerify] = useState<"offline" | "excel" | "none">("offline");
  const asked = useStudio((s) => s.auditPolicy);
  // Ready to press: the policy a question asked for, else the first few.
  const [mode, setMode] = useState<"pick" | "first">(asked ? "pick" : "first");
  const [first, setFirst] = useState<number | null>(5);
  const [picked, setPicked] = useState<string[]>(asked ? [asked] : []);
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

  // The check of a written workbook needs two policies or more.
  const beside = mode === "pick" && picked.length === 1 ? Array.from(valued).filter((p) => p !== picked[0]).slice(0, 1) : [];

  const generate = useMutation({
    mutationFn: () =>
      post<AuditRecord>(`/api/runs/${detail.run.id}/audit`, {
        policies: mode === "pick" ? [...picked, ...beside] : [],
        first: mode === "first" ? first : null,
        product,
        scenario: scenario || null,
        basis: basis || null,
        case: own(caseName) ? null : caseName,
        reference,
        verify,
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["run", detail.run.id] }),
  });

  return (
    <div className="flex flex-col gap-4">
      {!valuation && <Notice tone="warn">This is a run of type {runTypeLabel(detail.run.run_type)}. The workbook projects its policies, but not how the run combines them (stresses, IFRS 17 groups), so it is not reconciled with the policy results of the run.</Notice>}
      <div className="grid grid-cols-1 items-start gap-4 @5xl/main:grid-cols-[360px_minmax(0,1fr)]">
        <Card title="Workbook" subtitle="One product, one scenario and one case per workbook">
          <div className="flex flex-col gap-3">
            {products.length > 1 && (
              <Field label="Product">
                <Select value={product} onChange={(v) => { setProduct(v); setPicked([]); }} options={products.map((p): [string, string] => [p, productLabel(p)])} />
              </Field>
            )}
            {cases.length > 1 && (
              <Field label="Case" hint="The shocks of a case become the run parameters of the workbook">
                <Select value={caseName} onChange={setCaseName} options={(cases.length ? cases : ["Base"]).map((c): [string, string] => [c, caseLabel(c)])} />
              </Field>
            )}
            <p className="type-small text-text-2">
              {mode === "first" ? `The first ${first ?? "few"} policies of the run. ` : picked.length ? `${picked.slice(0, 3).join(", ")}${picked.length > 3 ? ` and ${picked.length - 3} more` : ""}. ` : "Choose policies in the table. "}
              {beside.length > 0 && `${beside[0]} is added, because the check needs two policies. `}
              Every formula is checked against AVK. This can take a minute.
            </p>
            {generate.error && <Notice tone="error">{(generate.error as Error).message}</Notice>}
            <Button variant="primary" className="self-start" icon={<FileSpreadsheet size={15} />} busy={generate.isPending} disabled={mode === "pick" ? !picked.length || (picked.length === 1 && all.isPending) : !first} onClick={() => generate.mutate()}>
              Make the workbook
            </Button>
            <details>
              <summary>Options</summary>
              <div className="mt-3 flex flex-col gap-3">
                <Field label="Basis" hint="One basis keeps the workbook smaller">
                  <Select value={basis} onChange={setBasis} options={[["", "Every basis"], ...(info?.bases ?? []).map((b): [string, string] => [b, basisLabel(b)])]} />
                </Field>
                <Field label="Scenario path" hint="Leave empty for the first path of the run">
                  <Input value={scenario} onChange={(e) => setScenario(e.target.value)} placeholder="First path" />
                </Field>
                <Field label="AVK values to store for the checks">
                  <Select
                    value={reference}
                    onChange={setReference}
                    options={[
                      ["auto", "Every column while it fits"],
                      ["all", "Every column"],
                      ["outputs", "Output columns only"],
                      ["none", "None, formulas only"],
                    ]}
                  />
                </Field>
                <div className="flex flex-col gap-1">
                  <span className="type-caption text-text-2">Check after writing</span>
                  <Segmented label="Check after writing" value={verify} onChange={setVerify} options={[["offline", "AVK"], ["excel", "Excel"], ["none", "None"]]} />
                  <span className="type-caption font-normal text-text-2">
                    {verify === "offline" ? "AVK recalculates every formula of the workbook for every chosen policy and compares each column with the engine." : verify === "excel" ? "Excel opens the workbook, selects each policy, recalculates and reads the Checks sheet. Needs Windows with Excel." : "The workbook is written and not checked."}
                  </span>
                </div>
              </div>
            </details>
          </div>
        </Card>
        <Card
          title="Policies to include"
          subtitle={`Up to ${LIMIT} policies valued in this run. The workbook projects one at a time, chosen with its selector, so more policies hardly make it larger.`}
          actions={<Segmented label="How to choose policies" value={mode} onChange={setMode} options={[["first", "The first ones"], ["pick", `Choose (${picked.length})`]]} />}
          padded={false}
        >
          {mode === "first" ? (
            <div className="flex items-end gap-3 p-4">
              <Field label="How many, from the start of the run" hint={`2 to ${LIMIT}`}>
                <NumberInput value={first} step={1} min={2} max={LIMIT} onChange={(v) => setFirst(v === null ? null : Math.min(LIMIT, Math.max(2, Math.round(v))))} />
              </Field>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
                <Button size="sm" disabled={!fromSelection.length} onClick={() => setPicked(fromSelection.slice(0, LIMIT))} title="The policies selected under Model points that this run valued">
                  Use the selection from Policies ({fromSelection.length})
                </Button>
                <Button size="sm" variant="ghost" disabled={!picked.length} onClick={() => setPicked([])}>
                  Clear
                </Button>
                {picked.length >= LIMIT && <Chip tone="warn">Limit of {LIMIT} reached</Chip>}
                <div className="type-caption ml-auto max-w-[50%] truncate font-normal text-text-2" title={picked.join(", ")}>
                  {picked.join(", ")}
                </div>
              </div>
              {page.error && <div className="p-3"><Unread what="The policies" error={page.error} retry={page.refetch} busy={page.isFetching} /></div>}
              {file ? <DataGrid what="policies" page={page.data} state={grid} onState={setGrid} loading={page.isFetching} selectable selected={selected} onToggle={toggle} keyColumn="Policy_Number" height="42vh" /> : <Notice className="m-3">This run wrote no policy results for {productLabel(product)}. Use First ones instead.</Notice>}
            </>
          )}
        </Card>
      </div>
      <History detail={detail} />
      <Card title="What the workbook holds" subtitle="Its formulas are translated from those of the product, never written by hand, so a change to a product reaches the next workbook">
        <div className="grid grid-cols-1 gap-x-8 gap-y-2 @3xl/main:grid-cols-2">
          {SHEETS.map(([sheet, text]) => (
            <div key={sheet} className="type-small">
              <span className="font-semibold">{sheet}</span> <span className="text-text-2">{text}</span>
            </div>
          ))}
        </div>
        <div className="type-small mt-3 text-text-2">
          Rule for each column and month: |Excel − AVK| ≤ 1e-9 × |AVK| + 1e-12 × scale. The scale is the largest AVK value of the column and of the columns its formula reads.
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
  return (
    <div className="p-4">
      <div className="flex flex-wrap items-center gap-3">
        <FileSpreadsheet size={18} className="text-accent" aria-hidden="true" />
        <div className="min-w-56 flex-1">
          <div className="font-semibold break-words">{audit.file.split("/").pop()}</div>
          <div className="type-caption font-normal text-text-2">
            {[
              fmtTime(audit.created),
              audit.request.policies.length ? `${audit.request.policies.length} chosen ${audit.request.policies.length === 1 ? "policy" : "policies"}` : `first ${audit.request.first} policies`,
              caseLabel(audit.request.case ?? "Base"),
              audit.request.basis ? basisLabel(audit.request.basis) : "Every basis",
              audit.note,
            ].filter(Boolean).join(" · ")}
          </div>
        </div>
        <StatusChip status={audit.status} detail={active(audit.status) ? [audit.stage && stageLabel(audit.stage), fmtSeconds(audit.seconds ?? 0)].filter(Boolean).join(" · ") : undefined} />
        {v && <StatusChip status={v.ok ? "PASS" : "FAIL"} detail="checks" />}
        {r && (
          <a className="inline-flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[13px] font-medium text-on-accent hover:brightness-110" href={`/api/runs/${run}/download?path=${encodeURIComponent(audit.file)}`}>
            <Download size={14} aria-hidden="true" /> Download
          </a>
        )}
        {v && (
          <Button size="sm" variant="ghost" icon={<ListChecks size={14} />} onClick={() => setOpen(!open)}>
            {open ? "Hide checks" : "Show checks"}
          </Button>
        )}
      </div>
      {audit.status === "failed" && <Notice tone="error" className="mt-3">{audit.error || "The workbook could not be written. Generate it again."}</Notice>}
      {(audit.status === "interrupted" || audit.status === "stopped") && <Notice tone="warn" className="mt-3">The studio closed before this workbook was written. Generate it again.</Notice>}
      {r && (
        <div className="mt-3 grid grid-cols-2 gap-3 @3xl/main:grid-cols-5">
          <Stat label="Policies" value={r.policies} sub={`Scenario ${r.scenario} of ${r.scenario_count}`} />
          <Stat label="Projection" value={`${r.columns} × ${r.months}`} sub="Columns by months" />
          <Stat label="Live formulas" value={r.formulas.toLocaleString("en-GB")} />
          <Stat label="AVK values stored" value={r.reference_columns} sub={{ all: "Every column", outputs: "Output columns", none: "None" }[r.reference_mode] ?? r.reference_mode} />
          <Stat label="Reconciled with the run" value={r.reconciled_with ? "Yes" : "No"} sub={r.reconciled_with?.split(/[\\/]/).pop() ?? "No policy results to compare"} />
        </div>
      )}
      {open && v && (
        <div className="mt-3 overflow-hidden rounded-lg border border-border">
          <div className="type-small flex items-center gap-2 border-b border-border bg-surface-2 px-3 py-2">
            {v.ok ? <CheckCircle2 size={15} className="text-pos" /> : <XCircle size={15} className="text-neg" />}
            {v.engine}: {v.results.length} {v.results.length === 1 ? "policy" : "policies"} checked in {fmtSeconds(v.seconds)}
          </div>
          <table className="grid-table w-full">
            <thead>
              <tr>
                <th>Policy</th>
                <th>Result</th>
                <th className="num">Checks</th>
                <th>Workbook says</th>
                <th className="num">Largest error, as a share of the tolerance</th>
                <th>Where</th>
              </tr>
            </thead>
            <tbody>
              {v.results.map((row) => (
                <tr key={row.policy} className={cn(row.status !== "PASS" && "bg-neg-soft")}>
                  <td className="font-medium">{row.policy}</td>
                  <td>
                    <StatusChip status={row.status} />
                  </td>
                  <td className="num">{row.checks}</td>
                  <td>{row.workbook_status ?? NONE}</td>
                  <td className="num">{row.largest === null ? NONE : row.largest === 0 ? "–" : row.largest.toPrecision(3)}</td>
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
                  {f.policy} · {f.check} · {f.basis} · {f.error === null ? "no finite value" : f.error.toPrecision(3)} · first {f.first}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
