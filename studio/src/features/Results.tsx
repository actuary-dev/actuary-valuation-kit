import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Check, Copy, Download, FileSpreadsheet, GitCompare, Pencil, RotateCw, Search, Square, Trash2 } from "lucide-react";
import { Suspense, useEffect, useId, useRef, useState } from "react";
import { exportRun, request, useCapabilities, useCatalog, useMovers, useOutput, useRun, useRuns, useSeries } from "@/api/client";
import { rerun, type ScopeBody } from "@/api/scopes";
import type { OutputFile, RunDetail, RunMeta, TablePage } from "@/api/types";
import { confirmed } from "@/components/confirm";
import { DataGrid, initialGrid, type GridState } from "@/components/DataGrid";
import { Bars, LineChart } from "@/components/LineChart";
import { Button, Card, Chip, Dialog, Field, Input, NoRun, Notice, Num, PageHeader, Segmented, Select, Spinner, StatusChip, Unread } from "@/components/ui";
import { Answer, caseChange, Ifrs17Answer } from "@/features/Answer";
import { explain, headlineFigure, Reason, type Figure } from "@/features/Trace";
import { Try, useSliders } from "@/features/Try";
import { MoverTable, policyDate } from "@/features/Compare";
import { currencyText } from "@/features/RunReview";
import { cn, columnFormat, fmtBytes, fmtCell, fmtCompact, fmtDate, fmtNumber, fmtPct, fmtSeconds, fmtTime, runTypeLabel } from "@/lib/format";
import { caseLabel, columnLabel, outputLabel, productLabel, prose, readable, summaryText, variableHint } from "@/lib/labels";
import type { Part } from "@/lib/questions";
import { otherRunTypes } from "@/lib/capabilities";
import { commonPaths, leadMeasure, projection } from "@/lib/reporting";
import { active, stageLabel, statusOf } from "@/lib/status";
import { blocks, changeText, settingText } from "@/lib/reserveSettings";
import { ResultsViews } from "@/features/ResultsViews";
import { late } from "@/shell/late";
import { navigate, useOpen } from "@/shell/router";
import { loadDraft as loadStored } from "@/store/drafts";
import { draftChanges, draftKey, fromSetup, known, useStudio } from "@/store/studio";

const ExploreScreen = late(() => import("@/agents/Explore").then((m) => m.ExploreScreen));

export function ResultsScreen() {
  const explore = useOpen("explore");
  return <div className="flex min-h-full flex-col gap-4 @5xl/main:h-full">
    <ResultsViews view={explore === null ? "run" : "explore"} />
    {explore === null ? <Runs /> : <Suspense fallback={<Spinner />}><ExploreScreen at={explore} /></Suspense>}
  </div>;
}

function Runs() {
  const { openRun, setOpenRun, workspace } = useStudio();
  const runs = useRuns();
  const [all, setAll] = useState(false);
  const every = runs.data?.runs ?? [];
  const list = every.filter((r) => all || !workspace || r.workspace === workspace);
  // A run that has just started is open before the list knows it; a run of another workspace
  // stays out of this one, unless every run is listed.
  const elsewhere = every.some((r) => r.id === openRun) && !list.some((r) => r.id === openRun);
  const open = openRun && !elsewhere ? openRun : list[0]?.id ?? null;
  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 content-start gap-4 @5xl/main:grid-cols-[var(--list-width)_minmax(0,1fr)] @5xl/main:content-stretch">
      {/* Narrow, the list would push the answer below the fold, so it becomes one line. */}
      {list.length > 0 && <Select className="@5xl/main:hidden" label="Run shown" value={open ?? ""} onChange={setOpenRun} options={list.map((r) => [r.id, `${r.label} · ${fmtTime(r.created)}`])} />}
      {(!runs.isSuccess || every.length > 0) && <section aria-label="Runs" className={cn("min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface @5xl/main:flex", list.length ? "hidden" : "flex")}>
        <div className="flex items-center gap-2 border-b border-border px-3 py-2.5">
          <span className="type-subhead flex-1">Runs</span>
          <Segmented label="Runs listed" value={all ? "all" : "ws"} onChange={(v) => setAll(v === "all")} options={[["ws", "This book"], ["all", "All"]]} />
        </div>
        <div className="scroll-thin min-h-0 flex-1 overflow-auto p-2">
          {list.map((r) => (
            <RunItem key={r.id} run={r} open={r.id === open} onClick={() => setOpenRun(r.id)} />
          ))}
          {runs.isPending && <Spinner label="Loading the runs" />}
          {runs.error && !runs.data && <Unread what="The list of runs" error={runs.error} retry={runs.refetch} busy={runs.isFetching} />}
        </div>
      </section>}
      <div className={cn("min-w-0", runs.isSuccess && !every.length && "col-span-full")}>
        {open ? <RunView key={open} id={open} /> : runs.isSuccess && <div className="flex flex-col gap-4">
          <PageHeader title="Results" subtitle="What a run found, what moved it, and where each figure comes from." />
          <NoRun icon={<BarChart3 size={30} />} title={every.length ? "No run of this book yet" : undefined}>Ask a question on Home and its answer opens here.</NoRun>
        </div>}
      </div>
    </div>
  );
}

const count = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : "s"}`;

function RunItem({ run, open, onClick }: { run: RunMeta; open: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} aria-current={open || undefined} className={cn("mb-1 flex w-full flex-col gap-0.5 rounded-md px-2.5 py-2 text-left hover:bg-surface-2", open && "bg-accent-soft hover:bg-accent-soft")}>
      <div className="flex items-center gap-2">
        <span title={run.label} className={cn("min-w-0 flex-1 truncate text-[13px] font-semibold", open && "text-accent-text")}>{run.label}</span>
        <StatusChip status={run.status} detail={run.status === "running" && run.stage ? stageLabel(run.stage) : undefined} />
      </div>
      <div className="type-caption font-normal text-text-2">
        {runTypeLabel(run.run_type)} · {run.products.map(productLabel).join(", ")}
      </div>
      <div className="type-caption font-normal text-text-2">
        {[fmtTime(run.created), fmtSeconds(run.seconds), run.changes ? count(run.changes, "change") : ""].filter(Boolean).join(" · ")}
      </div>
    </button>
  );
}

function Rename({ run, onClose }: { run: RunMeta; onClose: () => void }) {
  const client = useQueryClient();
  const [label, setLabel] = useState(run.label);
  const save = useMutation({
    mutationFn: () => request(`/api/runs/${run.id}`, { method: "PATCH", body: JSON.stringify({ label: label.trim() }) }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["run", run.id] });
      void client.invalidateQueries({ queryKey: ["runs"] });
      onClose();
    },
  });
  const same = !label.trim() || label.trim() === run.label;
  return (
    <Dialog
      open
      onOpenChange={(next) => !next && onClose()}
      title="Rename the run"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={same} busy={save.isPending} onClick={() => save.mutate()}>Rename</Button>
        </>
      }
    >
      <form onSubmit={(event) => { event.preventDefault(); if (!same && !save.isPending) save.mutate(); }}>
        <Field label="Name"><Input value={label} maxLength={200} onChange={(e) => setLabel(e.target.value)} autoFocus /></Field>
      </form>
      {save.error && <Notice tone="error" className="mt-3">{save.error.message}</Notice>}
    </Dialog>
  );
}

type Tab = "overview" | "charts" | "tables" | "provenance" | "logs";

function RunView({ id }: { id: string }) {
  const detail = useRun(id);
  const client = useQueryClient();
  const { loadDraft, setOpenRun, setCompare, compare, setAuditRun, openTable, setOpenTable } = useStudio();
  const [picked, setPicked] = useState<Tab | null>(openTable ? "tables" : null);
  const [table, setTable] = useState(openTable);
  const setTab = setPicked;
  // A figure followed from an answer opens its table once; later visits start at the overview.
  useEffect(() => {
    if (!openTable) return;
    setTable(openTable);
    setPicked("tables");
    setOpenTable(null);
  }, [openTable, setOpenTable]);
  const [renaming, setRenaming] = useState(false);
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["run", id] });
    void client.invalidateQueries({ queryKey: ["runs"] });
  };
  const stop = useMutation({ mutationFn: () => request(`/api/runs/${id}/stop`, { method: "POST" }), onSettled: refresh });
  const remove = useMutation({
    mutationFn: () => request(`/api/runs/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setOpenRun(null);
      return client.invalidateQueries({ queryKey: ["runs"] });
    },
  });
  const excel = useMutation({ mutationFn: () => exportRun(id, detail.data?.run.label ?? id) });
  const again = useMutation({
    mutationFn: () => rerun(id),
    onSuccess: (started) => {
      void client.invalidateQueries({ queryKey: ["runs"] });
      setOpenRun(started.run.id);
    },
  });
  const edit = useMutation({
    mutationFn: async ({ run, setup }: RunDetail) => {
      const key = draftKey(run.workspace, run.run_file);
      await loadStored(key).catch(() => undefined);
      const { drafts, saved } = useStudio.getState();
      if (!known(saved[key])) throw new Error(`Your changes to ${run.run_file} could not be read, so this run's setup was not opened over them. Try again.`);
      const changes = drafts[key] ? draftChanges(drafts[key]) : 0;
      if (changes && !(await confirmed({ title: `Replace your ${count(changes, "change")}?`, body: `You have ${count(changes, "change")} to ${run.run_file}. Opening the setup of this run replaces ${changes === 1 ? "it" : "them"}.`, action: "Replace", danger: true }))) return;
      loadDraft(run.workspace, run.run_file, fromSetup(setup));
      navigate("setup");
    },
  });
  const status = detail.data?.run.status;
  useEffect(() => {
    if (status && !active(status)) void client.invalidateQueries({ queryKey: ["runs"] });
  }, [status, client]);
  if (!detail.data) {
    if (!detail.error) return <Spinner label="Loading the run" />;
    return (
      <Unread what="This run" error={detail.error} retry={detail.refetch} busy={detail.isFetching}>
        <Button size="sm" onClick={() => setOpenRun(null)}>Show the latest run</Button>
      </Unread>
    );
  }
  const { run } = detail.data;
  const busy = active(run.status);
  const problem = excel.error ?? again.error ?? edit.error ?? stop.error ?? remove.error;
  const tab = picked ?? (run.status === "failed" ? "logs" : blocks[run.run_type] ? "tables" : "overview");
  const askRemove = async () => {
    if (await confirmed({ title: "Delete this run?", body: `“${run.label}”, its outputs and its audit workbooks are deleted. This cannot be undone.`, action: "Delete", danger: true })) remove.mutate();
  };
  return (
    <div className="flex flex-col gap-4">
      <span role="status" className="sr-only">{`${run.label}: ${statusOf(run.status).label}`}</span>
      <PageHeader
        title={
          <span className="inline-flex max-w-full flex-wrap items-center gap-x-2.5 gap-y-1">
            <span className="min-w-0 break-words" title={run.label}>{run.label}</span>
            <button className="rounded p-1 text-text-3 hover:bg-surface-2 hover:text-text" onClick={() => setRenaming(true)} aria-label="Rename this run" title="Rename this run">
              <Pencil size={15} />
            </button>
            <StatusChip status={run.status} detail={busy && run.stage ? stageLabel(run.stage) : undefined} />
          </span>
        }
        subtitle={[runTypeLabel(run.run_type), run.products.map(productLabel).join(", "), `valued ${fmtDate(run.valuation_date)}`, recordedCurrency(detail.data), fmtTime(run.created), fmtSeconds(run.seconds)].filter(Boolean).join(" · ")}
        actions={
          // On a phone the buttons are one line that slides, so the answer stays in sight.
          <div className="scroll-thin -m-1 flex max-w-[calc(100%+0.5rem)] items-center gap-2 overflow-x-auto p-1 *:shrink-0 @3xl/main:flex-wrap">
            {busy && (
              <Button variant="danger" icon={<Square size={13} />} onClick={() => stop.mutate()} busy={stop.isPending}>
                Stop
              </Button>
            )}
            <Button variant="ghost" icon={<RotateCw size={14} />} disabled={busy} busy={again.isPending} onClick={() => again.mutate()} title="Run exactly the same scope again. It is refused if an input or the engine has changed.">
              Rerun
            </Button>
            <Button variant="primary" className="@max-3xl/main:order-first @3xl/main:order-last" icon={<Copy size={14} />} busy={edit.isPending} title="Open the setup of this run in the editor, to change it and run again" onClick={() => edit.mutate(detail.data)}>
              Edit and rerun
            </Button>
            <Button icon={<GitCompare size={14} />} disabled={run.status !== "completed"} onClick={() => { setCompare([compare[0] && compare[0] !== id ? compare[0] : null, id]); navigate("compare"); }}>
              Compare
            </Button>
            <Button icon={<FileSpreadsheet size={14} />} disabled={run.status !== "completed"} onClick={() => { setAuditRun(id); navigate("audit"); }}>
              Audit workbook
            </Button>
            <Button icon={<Download size={14} />} disabled={run.status !== "completed"} busy={excel.isPending} onClick={() => excel.mutate()} title="The figures and tables of this run, one sheet each">
              Excel
            </Button>
            <Button variant="ghost" icon={<Trash2 size={14} />} disabled={busy} busy={remove.isPending} onClick={() => void askRemove()} aria-label="Delete this run" title="Delete this run" />
          </div>
        }
      />
      {renaming && <Rename run={run} onClose={() => setRenaming(false)} />}
      {problem && (
        <Notice tone="error">
          <div role="alert">{problem.message}</div>
        </Notice>
      )}
      {run.status === "failed" && (
        <Notice tone="error">
          <p className="font-semibold">This run failed, so it has no complete results.</p>
          {run.error && <p className="mt-1 break-words whitespace-pre-wrap">{settingText(run.error)}</p>}
          <p className="mt-1">To change its setup, press Edit and rerun. To try the same again, press Rerun.</p>
        </Notice>
      )}
      {run.status === "stopped" && <Notice>This run was stopped before it finished, so its results are not complete. Press Rerun to start it again.</Notice>}
      {run.status === "interrupted" && <Notice tone="warn">The studio closed while this run was in progress, so its results are not complete. Press Rerun to start it again.</Notice>}
      {!!detail.data.drift.length && (
        <Notice tone="warn">
          <p>What this run found is no longer what was approved. Press Edit and rerun, then check and approve it again.</p>
          <ul className="list-disc pl-5">
            {detail.data.drift.map((line) => <li key={line}>{line}</li>)}
          </ul>
        </Notice>
      )}
      {busy ? (
        <Progress detail={detail.data} />
      ) : (
        <>
          <div className="scroll-thin overflow-x-auto">
            <Segmented
              label="Results view"
              className="max-w-none flex-nowrap whitespace-nowrap"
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
          </div>
          {tab === "overview" && <Overview detail={detail.data} />}
          {tab === "charts" && <Charts detail={detail.data} />}
          {tab === "tables" && <Tables key={table} detail={detail.data} first={table} />}
          {tab === "provenance" && <Provenance detail={detail.data} />}
          {tab === "logs" && <Card title="Logs"><Logs id={id} /></Card>}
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
    <Card title={detail.run.status === "queued" ? "Waiting to start" : "Under way"} subtitle="Validation, then projection in fixed blocks of 1,024 policies, then the output files">
      <ol className="flex flex-wrap items-center gap-x-2 gap-y-3">
        {STAGES.map((name, i) => (
          <li key={name} aria-current={i === at ? "step" : undefined} className="flex flex-1 items-center gap-2">
            <span className={cn("grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-semibold", i < at ? "bg-pos-soft text-pos" : i === at ? "animate-pulse bg-accent text-on-accent" : "bg-surface-2 text-text-2")}>{i < at ? <Check size={13} aria-label="Done" /> : i + 1}</span>
            <span className={cn("type-small", i === at ? "font-semibold" : "text-text-2")}>{stageLabel(name)}</span>
            {i < STAGES.length - 1 && <span className="h-px min-w-3 flex-1 bg-border" />}
          </li>
        ))}
      </ol>
      <div className="type-small mt-3 text-text-2">{fmtSeconds(detail.run.seconds) || "0 s"} so far. The first run of a product also compiles it; later runs load it from the cache.</div>
      <div className="mt-3">
        <Logs id={detail.run.id} live />
      </div>
    </Card>
  );
}

function Overview({ detail }: { detail: RunDetail }) {
  const impact = detail.files.find((f) => f.kind === "impact");
  const ifrs17 = detail.files.filter((f) => !f.path.includes("/") && ["rollforward", "ifrs17_group"].includes(f.kind)).sort((a, b) => b.kind.localeCompare(a.kind)); // a roll-forward first
  const sliders = useSliders(detail);
  const byProduct = new Map<string, typeof detail.headline>();
  detail.headline.forEach((h) => byProduct.set(h.product, [...(byProduct.get(h.product) ?? []), h]));
  return (
    <div className="flex flex-col gap-4">
      {ifrs17.slice(0, 1).map((file) => <Ifrs17Answer key={file.path} detail={detail} file={file} />)}
      {Array.from(byProduct.entries()).map(([product, items]) => <Answer key={product} detail={detail} items={items} />)}
      {byProduct.size > 1 && sliders.length > 0 && <Card><Try key={detail.run.id} detail={detail} sliders={sliders} /></Card>}
      {impact && <ImpactCard detail={detail} file={impact} />}
      <CaseMovers detail={detail} />
      <OnePolicy key={detail.run.id} detail={detail} />
      <NotCovered detail={detail} />
      {ifrs17.map((file) => <Ifrs17Card key={file.path} run={detail.run.id} file={file} />)}
      {detail.run.status === "completed" && !detail.headline.length && !impact && !ifrs17.length && <Notice>This run type has no headline figures. Its results are under Tables.</Notice>}
      {detail.changes.length > 0 && <ChangesCard detail={detail} />}
    </div>
  );
}

/** Brings a part of the page into view once, when a question or a link asked for it. */
function useAsked(part: Part, ready: boolean) {
  const { part: asked, setPart } = useStudio();
  const card = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const found = card.current;
    if (asked !== part || !ready || !found) return;
    const show = () => found.scrollIntoView({ block: "start" });
    show();
    found.focus({ preventScroll: true });
    setPart(null);
    // What loads above it meanwhile would push it out of sight again, until the person moves.
    if (!("ResizeObserver" in window)) return;
    const grown = new ResizeObserver(show);
    grown.observe(found.parentElement!);
    const stop = () => grown.disconnect();
    setTimeout(stop, 4000);
    for (const moved of ["wheel", "pointerdown", "keydown", "touchstart"]) window.addEventListener(moved, stop, { once: true, passive: true });
  }, [asked, part, ready, setPart]);
  return card;
}

const perPolicy = (detail: RunDetail) => detail.files.filter((f) => f.kind === "seriatim" && f.product);

/** The policies behind the effect of a case, compared with the base of the same run. */
function CaseMovers({ detail }: { detail: RunDetail }) {
  const files = perPolicy(detail);
  const cases = files.filter((f) => f.case && f.case !== "Base" && files.some((b) => b.product === f.product && b.case === "Base"));
  const [picked, setPicked] = useState<string>();
  const file = cases.find((f) => f.path === picked) ?? cases[0];
  const base = files.find((f) => f.product === file?.product && f.case === "Base");
  const headline = detail.headline.find((h) => h.product === file?.product);
  const measure = leadMeasure(Object.keys(headline?.values ?? {})) ?? "";
  const report = useMovers(detail.run.id, detail.run.id, base?.path, measure, undefined, null, file?.path);
  const card = useAsked("policies", !!report.data);
  if (!file || !base || !measure) return null;
  const many = new Set(cases.map((f) => f.product)).size > 1;
  return (
    <div ref={card} tabIndex={-1} className="scroll-mt-4 focus:outline-none">
      <Card title="Policies that drive the change" padded={false}
        subtitle={`${columnLabel(measure)}, policy by policy.${report.data ? ` ${policyDate(report.data)}` : ""}`}
        actions={cases.length > 1 && <Select label="Case" className="w-64" value={file.path} onChange={setPicked} options={cases.map((f): [string, string] => [f.path, [many && productLabel(f.product!), caseLabel(f.case!)].filter(Boolean).join(" · ")])} />}>
        {report.error ? <Notice tone="warn" className="m-3">{report.error.message}</Notice> : report.data ? <MoverTable report={report.data} sides={["Base", caseLabel(file.case!)]} /> : <Spinner label="Comparing the policies" />}
      </Card>
    </div>
  );
}

/** One policy's results, and the way to the workbook that calculates them. */
function OnePolicy({ detail }: { detail: RunDetail }) {
  const files = perPolicy(detail).filter((f) => !f.case || f.case === "Base");
  const [path, setPath] = useState(files[0]?.path);
  const catalog = useCatalog();
  const { auditPolicy, setAuditRun, setAuditPolicy } = useStudio();
  const [chosen, setTyped] = useState<string>();
  const typed = chosen ?? auditPolicy ?? undefined; // the policy a question named
  const list = useId();
  const all = useOutput(detail.run.id, path ?? null, { limit: 1000, columns: ["Policy_Number"] });
  const names = (all.data?.rows ?? []).map((r) => String(r[0]));
  const policy = (typed ?? names[0] ?? "").trim();
  const row = useOutput(detail.run.id, policy ? path ?? null : null, { limit: 5, q: policy });
  const card = useAsked("policy", !!row.data);
  if (!files.length || (all.data && !names.length)) return null;
  const at = row.data?.columns.indexOf("Policy_Number") ?? -1;
  const found = row.data?.rows.find((r) => String(r[at]).toLowerCase() === policy.toLowerCase());
  const product = files.find((f) => f.path === path)?.product ?? "";
  const steps = catalog.data?.[product]?.seriatim_steps ?? {};
  const headline = catalog.data?.[product]?.headline_step ?? 1;
  const early = row.data?.columns.map((c) => steps[c]).find((step) => step !== undefined && step !== headline);
  const opening = early === undefined ? null : { step: early, headline_step: headline, additive: true };
  const policyFigure = (measure: string): Figure | null => (steps[measure] === undefined ? null
    : { is: "traced", target: { run: detail.run.id, product, case: "Base", measure, step: steps[measure], policy: String(found![at]) } });
  const show = () => { setAuditRun(detail.run.id); setAuditPolicy(String(found![at])); navigate("audit"); };
  return (
    <div ref={card} tabIndex={-1} className="scroll-mt-4 focus:outline-none">
      <Card title="One policy" subtitle={`Its results in this run, and the calculation behind them.${opening ? ` ${policyDate(opening)}` : ""}`}>
        <div className="flex flex-wrap items-end gap-3">
          {files.length > 1 && <Field label="Product"><Select className="w-48" value={path!} onChange={(v) => { setPath(v); setTyped(undefined); }} options={files.map((f): [string, string] => [f.path, productLabel(f.product!)])} /></Field>}
          <Field label="Policy number"><Input list={list} className="w-56" value={typed ?? names[0] ?? ""} onFocus={(e) => e.target.select()} onChange={(e) => setTyped(e.target.value)} /></Field>
          <datalist id={list}>{names.map((n) => <option key={n} value={n} />)}</datalist>
          <Button icon={<FileSpreadsheet size={14} />} disabled={!found} onClick={show}>Show the calculation in Excel</Button>
        </div>
        {row.error ? <Unread what="This policy" error={row.error} retry={row.refetch} busy={row.isFetching} /> : found ? (
          <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5 @3xl/main:grid-cols-4">
            {row.data!.columns.map((c, i) => i !== at && typeof found[i] === "number" && found[i] !== 0 && (
              <div key={c} title={variableHint(c)}><dt className="type-caption text-text-2">{columnLabel(c)}</dt><dd className="font-medium tabular-nums"><Reason figure={policyFigure(c)} label={columnLabel(c)}>{fmtCell(found[i])}</Reason></dd></div>
            ))}
          </dl>
        ) : row.data && <p className="mt-3 text-text-2">No policy {policy} in this run. Choose one from the list.</p>}
      </Card>
    </div>
  );
}

/** The limits of this run: what it does not work out at all, the rules of its products, and its own notes. */
function NotCovered({ detail: { run } }: { detail: RunDetail }) {
  const known = useCapabilities();
  const card = useAsked("cover", known.isFetched);
  const other = otherRunTypes(known.data?.capabilities ?? [], run.products, run.run_type).map(runTypeLabel);
  const limits = run.products.flatMap((code) => (known.data?.limits?.[code] ?? []).map((text) => [text, code] as const));
  const of = (text: string) => limits.filter(([t]) => t === text).map(([, code]) => productLabel(code));
  const lines = [...new Set(limits.map(([text]) => text))].map((text) => (of(text).length < run.products.length ? `${of(text).join(", ")}: ${text}` : text));
  return (
    <div ref={card} tabIndex={-1} className="scroll-mt-4 focus:outline-none">
      <Card title="What this run does not cover" subtitle={`This is a run of the type ${runTypeLabel(run.run_type)}.`}>
        {other.length > 0 && <p className="mb-2">Each of these needs a run of its own: {other.join(", ")}. Choose the run type in <button className="font-medium text-accent-text underline" onClick={() => navigate("setup")}>Run setup</button>.</p>}
        {known.error && <p className="text-text-2">The limits of the products could not be read.</p>}
        <ul className="list-disc space-y-1 pl-5">{lines.map((line) => <li key={line}>{line}</li>)}</ul>
        {run.notes.length > 0 && <>
          <h3 className="type-subhead mt-4 mb-1">{count(run.notes.length, "note")} from the run</h3>
          <ul className="type-small list-disc space-y-1 pl-5 text-text-2">{run.notes.map((n) => <li key={n}>{settingText(summaryText(n))}</li>)}</ul>
        </>}
      </Card>
    </div>
  );
}

function ImpactCard({ detail, file }: { detail: RunDetail; file: OutputFile }) {
  const run = detail.run.id;
  const table = useOutput(run, file.path, { limit: 500 });
  const [metric, setMetric] = useState<string>("");
  if (!table.data) return table.error ? <Unread what="The case impacts" error={table.error} retry={table.refetch} busy={table.isFetching} /> : <Spinner label="Loading the case impacts" />;
  const cols = table.data.columns;
  const metrics = cols.filter((c) => !["Product", "Case"].includes(c) && !/_CHANGE(_PCT)?$/i.test(c));
  const chosen = metric || leadMeasure(metrics);
  const ci = cols.indexOf("Case");
  // The run itself, or the opening position of a roll-forward, is no case to compare with the base.
  const rows = table.data.rows.filter((r) => !["StressCapital", "Opening", "Prior assumptions"].includes(String(r[ci])));
  if (rows.every((r) => r[ci] === "Base")) return null;
  const pi = cols.indexOf("Product");
  const several = new Set(rows.map((r) => r[pi])).size > 1;
  const change = cols.indexOf(`${chosen}_CHANGE`);
  const pct = cols.indexOf(`${chosen}_CHANGE_PCT`);
  const value = cols.indexOf(chosen);
  const amount = columnFormat(rows.map((r) => r[value]));
  const moved = columnFormat(rows.map((r) => r[change]));
  const headlineOf = (r: unknown[], of = String(r[ci])) => detail.headline.find((h) => h.product === (pi < 0 ? h.product : r[pi]) && h.case === of);
  const valueOf = (r: unknown[]): Figure | null => {
    const h = headlineOf(r);
    return h && typeof r[value] === "number" ? headlineFigure(run, h, chosen) : null;
  };
  const changeOf = (r: unknown[]) => {
    const [base, h] = [headlineOf(r, "Base"), headlineOf(r)];
    return base && h && h !== base && typeof r[change] === "number" ? caseChange(run, base, h, chosen) : null;
  };
  // The case that moves the chosen measure most, said first.
  const based = new Set(rows.filter((r) => r[ci] === "Base" && typeof r[value] === "number").map((r) => r[pi]));
  const most = rows.filter((r) => r[ci] !== "Base" && based.has(r[pi]) && typeof r[change] === "number" && r[change] !== 0).sort((a, b) => Math.abs(b[change] as number) - Math.abs(a[change] as number))[0];
  const measure = columnLabel(chosen).replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase());
  return (
    <Card title={most ? `${caseLabel(String(most[ci])).replace(/^[a-z]/, (c) => c.toUpperCase())} moves the ${measure}${rows.length > 2 ? " most" : ""}: ${fmtCompact(most[change] as number)}${pct >= 0 && typeof most[pct] === "number" ? `, ${fmtPct(most[pct] as number, 1)}` : ""}` : "Case impacts"} subtitle={rows.length < table.data.total ? `Showing the first ${rows.length} of ${table.data.total} case rows. See Tables for all cases.` : "Each case against the base, on the valuation date"} actions={<Select label="Measure" className="h-8 w-72" value={chosen} onChange={setMetric} options={metrics.map((m): [string, string] => [m, columnLabel(m)])} />}>
      <div className="grid grid-cols-1 items-start gap-5 @7xl/main:grid-cols-2">
        <div className="scroll-thin max-h-[26rem] overflow-auto rounded-lg border border-border"><table className="grid-table w-full">
          <thead>
            <tr>
              {several && <th>Product</th>}
              <th>Case</th>
              <th className="num">Value</th>
              <th className="num">Change</th>
              <th className="num">Change %</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {several && <td>{productLabel(String(r[pi]))}</td>}
                <td className="font-medium" title={String(r[ci])}>{caseLabel(String(r[ci]))}</td>
                <td className="num"><Reason figure={valueOf(r)} label={`${columnLabel(chosen)}, ${caseLabel(String(r[ci]))}`}><Num value={r[value]} format={amount} /></Reason></td>
                <td className="num"><Reason figure={changeOf(r)} label={`change with ${caseLabel(String(r[ci]))}`}><Num value={change >= 0 ? r[change] : null} format={moved} /></Reason></td>
                <td className="num">{fmtPct(pct >= 0 ? (r[pct] as number) : null)}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
        <div>
          <p className="type-small mb-2 text-text-2">Change in {measure}</p>
          <Bars items={rows.filter((r) => r[ci] !== "Base").map((r) => ({ label: `${several ? `${productLabel(String(r[pi]))} · ` : ""}${caseLabel(String(r[ci]))}`, value: change >= 0 ? (r[change] as number) : null }))} format={(v) => fmtCompact(v)} />
        </div>
      </div>
    </Card>
  );
}

export function Ifrs17Card({ run, file }: { run: string; file: OutputFile }) {
  const [offset, setOffset] = useState(0);
  const limit = 10;
  const table = useOutput(run, file.path, { offset, limit });
  if (!table.data) return table.error ? <Unread what="The contract groups" error={table.error} retry={table.refetch} busy={table.isFetching} /> : <Spinner label="Loading the contract groups" />;
  const { columns: cols, rows, total, totals, offset: start } = table.data;
  const keys = ["Product", "portfolio", "cohort", "profitability"].filter((c) => cols.includes(c));
  if (!totals || !keys.length) return <Notice>There are no group totals for {file.path}. Its rows are under Tables.</Notice>;
  const values = Object.keys(totals);
  const format = Object.fromEntries(values.map((c) => [c, columnFormat([totals[c].value, ...rows.map((r) => r[cols.indexOf(c)])])]));
  const title = file.kind === "rollforward" ? "IFRS 17 roll-forward" : "IFRS 17 contract groups";
  const mixed = [...new Set(values.flatMap((c) => totals[c].currencies ?? []))].sort();
  const range = total ? `${start + 1}–${start + rows.length} of ${fmtNumber(total)} groups` : "No groups";
  return (
    <Card
      title={title}
      subtitle={range}
      actions={total > limit && <>
        <Button size="sm" disabled={table.isFetching || !start} onClick={() => setOffset(Math.max(0, start - limit))}>Previous</Button>
        <Button size="sm" disabled={table.isFetching || start + rows.length >= total} onClick={() => setOffset(start + limit)}>Next</Button>
      </>}
      padded={false}
    >
      <div className="scroll-thin overflow-x-auto">
        <table className="grid-table wrap-heads w-full">
          <thead>
            <tr>
              {keys.map((c) => <th key={c} title={variableHint(c)}>{columnLabel(c)}</th>)}
              {values.map((c) => <th key={c} title={variableHint(c)} className="num">{columnLabel(c)}</th>)}
            </tr>
          </thead>
          <tbody>
            <tr className="bg-accent-soft font-semibold">
              <td colSpan={keys.length}>
                All {fmtNumber(total)} groups
                {!!mixed.length && <span className="type-caption block font-normal text-text-2">In {mixed.join(" and ")}, so not added</span>}
              </td>
              {values.map((c) => (
                <td key={c} className="num">
                  {totals[c].currencies ? <span className="type-caption font-normal text-text-2">No total</span> : totals[c].missing > 0 ? <span className="type-caption text-warn">{totals[c].missing} missing</span> : <Num value={totals[c].value} format={format[c]} />}
                </td>
              ))}
            </tr>
            {rows.map((r, i) => (
              <tr key={start + i}>
                {keys.map((c) => <td key={c}>{c === "Product" ? productLabel(String(r[cols.indexOf(c)] ?? "")) : String(r[cols.indexOf(c)] ?? "")}</td>)}
                {values.map((c) => <td key={c} className="num"><Reason quiet figure={{ is: "written", run, label: columnLabel(c), measure: c, value: r[cols.indexOf(c)] as number | null, file: file.path, where: keys.map((k) => k === "Product" ? productLabel(String(r[cols.indexOf(k)] ?? "")) : String(r[cols.indexOf(k)] ?? "")).join(" · ") }} label={columnLabel(c)}><Num value={r[cols.indexOf(c)]} format={format[c]} /></Reason></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ChangesCard({ detail }: { detail: RunDetail }) {
  return (
    <Card title="What this run changed" subtitle={`Compared with ${detail.run.run_file} as it is stored`} padded={false}>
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
                <Chip>{readable(c.kind)}</Chip>
              </td>
              <td className="font-medium">{c.kind === "setting" ? settingText(c.name) === c.name ? readable(c.name) : settingText(c.name) : c.name}</td>
              <td className="max-w-[40rem] whitespace-normal text-[12px]">
                {changeText(c.name, c.detail, detail.setup.settings).replace(" -> ", " → ")}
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
  const page = head.isPlaceholderData ? undefined : head.data;
  const numeric = (page?.all_columns ?? []).filter((c) => !["Projection_Step", "Calendar_Month", "Policy_Month", "Scenario", "MODAL_FACTOR"].includes(c) && ["int", "float"].includes(page!.dtypes[c]));
  const defaults = (product?.headline_metrics ?? []).filter((m) => numeric.includes(m) && !m.endsWith("_PP_RESERVING")).slice(0, 3);
  const [columns, setColumns] = useState<string[]>([]);
  const chosen = columns.length ? columns : defaults.length ? defaults : numeric.slice(0, 2);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState("");
  const { paths, error } = commonPaths(page, page);
  const scenario = paths.includes(selected) ? selected : paths[0];
  const ready = !!page && !error && chosen.length > 0;
  const series = useSeries(detail.run.id, file?.path ?? null, ready ? ["Projection_Step", ...chosen] : [], scenario);
  const data = series.data && projection(series.data, chosen);
  if (!aggregates.length) return <Notice>This run has no totals by month, so there is nothing to plot. Its figures are under Tables.</Notice>;
  const outputs = new Map((product?.outputs ?? []).map((o) => [o.name, o]));
  const toggle = (c: string) => setColumns(chosen.includes(c) ? chosen.filter((x) => x !== c) : [...chosen, c].slice(-8));
  const problem = head.error?.message ?? error ?? series.error?.message ?? (page && !chosen.length ? "This output has no numeric columns to plot." : null);
  return (
    <div className="grid grid-cols-1 gap-4 @3xl/main:grid-cols-[minmax(0,1fr)_280px]">
      <Card
        title={outputLabel(file)}
        subtitle={scenario ? `Path ${scenario} of ${paths.length}` : "Month by month"}
        actions={<div className="flex flex-wrap gap-2">
          {aggregates.length > 1 && <label className="type-small flex items-center gap-2">Output <Select className="h-8 max-w-64" value={file.path} onChange={(v) => { setPath(v); setSelected(""); setColumns([]); setQuery(""); }} options={aggregates.map((f): [string, string] => [f.path, `${f.product ? `${productLabel(f.product)} · ` : ""}${outputLabel(f)}`])} /></label>}
          {paths.length > 0 && <label className="type-small flex items-center gap-2">Path <Select className="h-8 max-w-40" value={scenario} onChange={setSelected} options={paths} /></label>}
        </div>}
      >
        {problem ? <Notice tone="warn">{problem}</Notice> : !series.data ? <Spinner label="Loading the series" /> : !data ? (
          <Notice tone="warn">Some months are missing or appear twice, so the lines cannot be drawn. The months are listed under Tables.</Notice>
        ) : <LineChart x={data.x} from={detail.run.valuation_date} series={chosen.map((c, i) => ({ name: columnLabel(c), values: data.series[i] }))} height={340} />}
      </Card>
      <Card title="Lines to draw" subtitle="Up to 8 at a time" padded={false}>
        <div className="border-b border-border p-2">
          <div className="relative">
            <Search size={14} className="absolute top-[9px] left-2.5 text-text-3" aria-hidden="true" />
            <Input className="h-8 pl-8" placeholder="Find a column" aria-label="Find a column" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
        </div>
        <div className="scroll-thin max-h-[420px] overflow-auto p-1">
          {numeric
            .filter((c) => !query || `${c} ${columnLabel(c)}`.toLowerCase().includes(query.trim().toLowerCase()))
            .map((c) => (
              <label key={c} className="flex cursor-pointer items-start gap-2 rounded px-2 py-1.5 hover:bg-surface-2" title={[prose(outputs.get(c)?.definition), variableHint(c)].filter(Boolean).join("\n")}>
                <input type="checkbox" className="mt-0.5" checked={chosen.includes(c)} onChange={() => toggle(c)} />
                <span className="type-small min-w-0">{columnLabel(c)}</span>
              </label>
            ))}
        </div>
      </Card>
    </div>
  );
}

const LABELS = new Set(["Projection_Step", "Calendar_Month", "Policy_Month", "Scenario", "Policy_Number"]);

/** What a cell of an output table is a figure of. */
export function cellFigure(detail: RunDetail, file: OutputFile, steps: Record<string, number>, columns: string[], column: string, row: unknown[]): Figure {
  const at = (name: string) => row[columns.indexOf(name)];
  const [policy, step, path] = [at("Policy_Number"), at("Projection_Step") ?? steps[column], at("Scenario")];
  const value = at(column);
  const nested = file.path.split("/").length > 2; // the opening position of a roll-forward, say
  if (file.product && !nested && file.case !== "StressCapital" && ["aggregate", "seriatim", "policy_month"].includes(file.kind) && typeof step === "number" && !LABELS.has(column))
    return { is: "traced", target: { run: detail.run.id, product: file.product, case: file.case ?? "Base", measure: column, step, path: path == null ? undefined : String(path), policy: policy == null ? undefined : String(policy) } };
  return { is: "written", run: detail.run.id, label: columnLabel(column), measure: column, value: typeof value === "number" ? value : null, file: file.path, where: [outputLabel(file), ...columns.flatMap((_, i) => (typeof row[i] === "string" ? [String(row[i])] : [])).slice(0, 4)].join(" · ") };
}

function tableOrder(file: OutputFile) {
  const index = ["us_reserves", "solvency_ii_technical_provisions", "solvency_ii_capital", "solvency_ii_balance_sheet",
    "solvency_ii_own_funds_movement", "solvency_ii_risk_margin", "solvency_ii_curve", "solvency_ii_paths", "solvency_ii_policies", "reserve_by_policy", "us_scenario_reserves"]
    .findIndex(name => file.path.endsWith(name + ".csv"));
  return index < 0 ? 100 : index;
}

function tableText(column: string, text: string) {
  if (column === "Product") return text.split(" + ").map(productLabel).join(" + ");
  if (column === "Item" || column === "Rule") return readable(text);
  return ["Rule_Version", "Note", "Remark"].includes(column) ? settingText(text) : text;
}

// Ratios and counts share a column with money. Keep enough places to read the test result.
const ratioFormat = new Intl.NumberFormat("en-GB", { maximumSignificantDigits: 6 }).format;

// Put the figure beside its name, ahead of the repeated date and rule version.
function reservePage(page: TablePage): TablePage {
  const order = ["Item", "AMOUNT", "Amount", "Product"];
  const columns = [...new Set([...order.filter(c => page.columns.includes(c)), ...page.columns])];
  const indices = columns.map(c => page.columns.indexOf(c));
  const rows = page.rows.map(row => indices.map((index, i) => {
    const cell = row[index];
    return typeof cell === "string" ? tableText(columns[i], cell) : cell;
  }));
  return { ...page, columns, rows };
}

function Tables({ detail, first }: { detail: RunDetail; first: string | null }) {
  const files = detail.files.filter((f) => f.kind !== "record");
  const reserves = blocks[detail.run.run_type];
  if (reserves) files.sort((a, b) => tableOrder(a) - tableOrder(b));
  // The source of a figure names its table by path or by the kind of output it is.
  const named = files.find((f) => first && (f.path === first || f.kind === first || outputLabel(f) === first)) ?? files.find((f) => first && outputLabel(f).startsWith(first));
  const [path, setPath] = useState((named ?? files[0])?.path ?? "");
  const file = files.find((f) => f.path === path) ?? files[0];
  const [grid, setGrid] = useState<GridState>(initialGrid(200));
  const page = useOutput(detail.run.id, file?.path ?? null, grid);
  const catalog = useCatalog();
  const outputs = new Map((file?.product ? catalog.data?.[file.product]?.outputs ?? [] : []).map((o) => [o.name, o]));
  const steps = (file?.product && catalog.data?.[file.product]?.seriatim_steps) || {};
  if (!file) return <Notice>This run wrote no tables. Press Rerun to value it again.</Notice>;
  const special = reserves && tableOrder(file) < 100;
  const table = special && page.data ? reservePage(page.data) : page.data;
  const item = page.data?.columns.indexOf("Item") ?? -1;
  return (
    <div className="grid grid-cols-1 gap-4 @5xl/main:grid-cols-[260px_minmax(0,1fr)]">
      <div className="scroll-thin grid max-h-48 content-start gap-1 overflow-auto sm:grid-cols-2 @5xl/main:max-h-none @5xl/main:grid-cols-1">
        {files.map((f) => (
          <button key={f.path} onClick={() => { setPath(f.path); setGrid(initialGrid(200)); }} aria-current={f.path === file.path || undefined} className={cn("min-w-0 rounded-md px-3 py-2 text-left hover:bg-surface-2", f.path === file.path && "bg-accent-soft text-accent-text")}>
            <div className={cn(!reserves && "truncate", "text-[13px] font-medium")} title={f.path}>
              {outputLabel(f)}
            </div>
            <div className="type-caption font-normal text-text-2">{[f.product && productLabel(f.product), fmtBytes(f.size)].filter(Boolean).join(" · ")}</div>
          </button>
        ))}
      </div>
      <div className="min-w-0 overflow-hidden rounded-xl border border-border bg-surface">
        {reserves && <p className="type-caption px-3 pt-3 text-text-2">
          {file.path === "solvency_ii_curve.csv" ? "Maturities in years. Annual rates as decimals." :
            `Amounts in ${recordedCurrency(detail) || "the run currency"}. Rates and ratios as decimals. Coverage in times.`}
        </p>}
        {page.error && <div className="p-3"><Unread what="This table" error={page.error} retry={page.refetch} busy={page.isFetching} /></div>}
        <DataGrid
          page={table}
          state={grid}
          onState={setGrid}
          loading={page.isFetching}
          height="calc(100vh - 340px)"
          columnTitle={(c) => prose(outputs.get(c)?.definition)}
          wrap={special ? ["Note", "Remark", "Item", "Rule_Version"] : undefined}
          numberFormat={special && item >= 0 ? (column, index) =>
            /^(amount|mean|standard_error)$/i.test(column) && /_ratio$|^paths$/i.test(String(page.data!.rows[index][item])) ? ratioFormat : undefined : undefined}
          onFigure={(column, row) => explain(cellFigure(detail, file, steps, table!.columns, column, row))}
          toolbar={
            <a className="type-small inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 hover:bg-surface-2" href={`/api/runs/${detail.run.id}/download?path=${encodeURIComponent(`output/${file.path}`)}`}>
              <Download size={13} aria-hidden="true" /> Download CSV
            </a>
          }
        />
      </div>
    </div>
  );
}

/** The run's currency, or each product's where they differ; empty when none is recorded. */
function recordedCurrency({ run, record }: RunDetail): string {
  const scope = record?.scope as ScopeBody | undefined;
  return run.currency ?? (scope?.currencies ? currencyText(scope) : "");
}

function Provenance({ detail }: { detail: RunDetail }) {
  const record = (detail.record ?? {}) as Record<string, unknown>;
  const inputs = Object.values((record.inputs as Record<string, { path: string; sha256: string }>) ?? {});
  const kernels = (record.kernel_identities as Record<string, string>) ?? {};
  const timings = Object.entries((record.timings as Record<string, number>) ?? {});
  const counts = timings.filter(([name]) => name.startsWith("count_"));
  const stages = timings.filter(([name]) => !name.startsWith("count_"));
  const { run } = detail;
  const build = (record.build as Record<string, string>) ?? {};
  return (
    <div className="flex flex-col gap-4">
      {detail.changes.length > 0 ? <ChangesCard detail={detail} /> : <Notice>This run used {run.run_file} as it is stored, with no changes.</Notice>}
      <Card title="Scope" subtitle="One fingerprint of every setting, input, output choice and the engine build">
        {run.digest ? (
          <dl className="type-small grid grid-cols-[8rem_minmax(0,1fr)] gap-y-1.5">
            <dt className="text-text-2">Fingerprint</dt>
            <dd className="font-mono text-[12px] break-all">{run.digest}</dd>
            <dt className="text-text-2">Approved to run</dt>
            <dd>{run.approved.at ? `${run.approved.by || "No name given"}, ${fmtTime(run.approved.at)}` : "Started without a review"}</dd>
            <dt className="text-text-2">Currency</dt>
            <dd>{recordedCurrency(detail) || "Not stated: amounts read as $"}</dd>
            <dt className="text-text-2">Engine build</dt>
            <dd className="break-all">{build.build_id ?? "Not recorded"}</dd>
            {run.rerun_of && (
              <>
                <dt className="text-text-2">Rerun of</dt>
                <dd className="font-mono text-[12px]">{run.rerun_of}</dd>
              </>
            )}
          </dl>
        ) : (
          <p className="type-small text-text-2">This run did not record its scope.</p>
        )}
      </Card>
      <div className="grid grid-cols-1 gap-4 @5xl/main:grid-cols-3">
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
                <dt className="text-text-2">{productLabel(code)} kernel</dt>
                <dd className="truncate font-mono text-[11px]" title={identity}>
                  {identity}
                </dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card title="Timings" subtitle="Seconds">
          <dl className="type-small grid grid-cols-[1fr_auto] gap-y-1">
            {stages.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-text-2" title={variableHint(k)}>{readable(k)}</dt>
                <dd className="text-right tabular-nums">{v.toFixed(2)}</dd>
              </div>
            ))}
            {counts.length > 0 && <dt className="type-caption col-span-2 mt-2 border-t border-border pt-2 text-text-2">Counts</dt>}
            {counts.map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-text-2" title={variableHint(k)}>{readable(k.slice(6))}</dt>
                <dd className="text-right tabular-nums">{v.toLocaleString("en-GB")}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <Card title="Files">
          <div className="flex flex-col gap-1.5">
            {["run.json", "setup.json", "changes.json", "output/run_record.json"].map((f) => (
              <a key={f} className="type-small inline-flex items-center gap-2 text-accent-text hover:underline" href={`/api/runs/${detail.run.id}/download?path=${encodeURIComponent(f)}`}>
                <Download size={13} aria-hidden="true" /> {f}
              </a>
            ))}
          </div>
        </Card>
      </div>
      <Card title={`Input fingerprints (${inputs.length})`} subtitle="The SHA-256 of every file this run read. The read-me sheet of the audit workbook records the same." padded={false}>
        <div className="scroll-thin max-h-[40vh] overflow-auto" tabIndex={0} role="region" aria-label="Input fingerprints">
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
  const read = useQuery({
    queryKey: ["run-log", id, !!live],
    queryFn: () => request<{ logs: { name: string; text: string }[] }>(`/api/runs/${id}/log`),
    refetchInterval: live ? 1500 : false,
    staleTime: 0,
  });
  if (!read.data) return read.error ? <Unread what="The log" error={read.error} retry={read.refetch} busy={read.isFetching} /> : <Spinner label="Loading the log" />;
  const logs = read.data.logs.filter((log) => log.text.trim());
  if (!logs.length) return <div className="type-small text-text-2">{live ? "Nothing in the log yet." : "The log of this run is empty."}</div>;
  return (
    <div className="flex flex-col gap-3">
      {logs.map((l) => (
        <div key={l.name}>
          <div className="identifier mb-1">{l.name}</div>
          <pre tabIndex={0} aria-label={l.name} className="scroll-thin max-h-80 overflow-auto rounded-lg bg-surface-2 p-3 font-mono text-[12px] leading-5 whitespace-pre-wrap">{l.text}</pre>
        </div>
      ))}
    </div>
  );
}
