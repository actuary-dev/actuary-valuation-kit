import { type UseQueryResult, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Ban, Bot, CheckCircle2, CircleAlert, Download, FlaskConical, GitCompare, ListChecks, Loader2, Play, RotateCw, ShieldCheck, ShieldX, Sigma, Stamp } from "lucide-react";
import { Suspense, type ReactNode, useEffect, useState } from "react";
import { useAssistantStatus } from "@/api/assistant";
import { post, qs, refused, request, useWorkspaces } from "@/api/client";
import { submitScope, usable, useRunScope } from "@/api/scopes";
import { confirmed } from "@/components/confirm";
import { Button, Card, Chip, Empty, Field, Input, Notice, Num, NumberInput, PageHeader, radioKeys, Segmented, Select, Spinner, StatusChip, Toggle, Unread } from "@/components/ui";
import { cn, columnFormat, download, fmtAfter, fmtCell, fmtNumber, fmtPct, fmtTime } from "@/lib/format";
import { BASIS_OPTIONS, caseLabel, columnLabel, inCurrency, productLabel, prose, readable, tableLabel, variableHint } from "@/lib/labels";
import { active, statusOf, TONE_CLASS } from "@/lib/status";
import { late } from "@/shell/late";
import { useOpen } from "@/shell/router";
import { useConnection } from "@/store/connection";
import { toSetup, useDraft, useSaved, useStudio } from "@/store/studio";
import { ScopeFacts, ScopeState, useReview } from "./RunReview";
import { residual } from "./Trace";

// The operator's view of the job store and the approval register (src/avk/ui/studio/operations.py).

interface Settings {
  store: string;
  register: string;
  visibility: string;
  first_measure: string;
}

interface Rows {
  columns: string[];
  rows: unknown[][];
}

interface JobInfo {
  job_id: string;
  state: string;
  stage: string | null;
  tables: number;
  done: boolean;
  text: string;
  fraction: number;
  governance: string[];
  scenarios: string[];
  products: string[];
}

interface Comparison {
  lines: string[];
  stale: boolean;
  headline: { measure: string; base: number | null; shock: number | null; change: number | null } | null;
  table: Rows;
}

interface Trace {
  trace: {
    side: { scenario: string };
    product: string;
    measure: string;
    step: number;
    value: number | null;
    dictionary: Record<string, string | null>;
    expression: string | null;
    description: string | null;
    dependencies: string[];
    tables: Record<string, string>;
    currency: string | null;
    policy_count: number | null;
    policies_missing: number | null;
    reproduced: number | null;
    notes: string[];
  };
  policies: Rows | null;
}

type Tab = "run" | "jobs" | "compare" | "trace" | "approvals" | "agents";

const AgentDecisions = late(() => import("@/agents/Approvals").then((m) => m.AgentDecisions));

const message = (error: unknown) => (error instanceof Error ? error.message : String(error));
const list = (text: string) => text.split(",").map((item) => item.trim()).filter(Boolean);

export function OperationsScreen() {
  const settings = useQuery({ queryKey: ["operator-settings"], queryFn: () => request<Settings>("/api/operator/settings"), staleTime: Infinity });
  const client = useQueryClient();
  const agents = !!useAssistantStatus();
  const decision = useOpen("decision");
  const [tab, setTab] = useState<Tab>(decision === null ? "run" : "agents");
  useEffect(() => { if (decision !== null) setTab("agents"); }, [decision]);
  const [typed, setTyped] = useState<Partial<Places>>({});
  const [jobId, setJobId] = useState<string | null>(null);
  const store = typed.store || settings.data?.store || "";
  const jobs = useQuery({
    queryKey: ["operator-jobs", store],
    queryFn: () => request<Rows>(`/api/operator/jobs${qs({ store })}`),
    enabled: !!store,
    // Another program can add to the store, so an idle list is read again too, only less often.
    refetchInterval: (query) => (query.state.data?.rows.some((row) => active(String(row[1]))) ? 3000 : 15_000),
  });
  if (!settings.data) return settings.error ? <Unread what="The operator settings" error={settings.error} retry={settings.refetch} busy={settings.isFetching} /> : <Spinner label="Loading the operator settings" />;
  const places = { store, register: typed.register || settings.data.register };
  // The job that was launched or picked stays chosen, also while the list does not have it yet.
  const chosen = jobId ?? (jobs.data?.rows[0] ? String(jobs.data.rows[0][0]) : null);
  const chooseJob = (id: string) => {
    void client.invalidateQueries({ queryKey: ["operator-jobs"] });
    setJobId(id);
    setTab("jobs");
  };
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Operations"
        subtitle="Run a book as a job in the job store, watch it, compare base with shock, trace an amount to its policies and keep the approval register."
      />
      <Card>
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Job store" hint="The folder where governed jobs are kept">
            <Place value={store} onCommit={(value) => { setTyped({ ...typed, store: value }); setJobId(null); }} />
          </Field>
          <Field label="Approval register" hint="Where approved assumption sets are recorded">
            <Place value={places.register} onCommit={(value) => setTyped({ ...typed, register: value })} />
          </Field>
          <Field label="Policy visibility" hint="How much of a policy is shown here. It is set when the studio starts">
            <div className="flex h-9 items-center">
              <Chip>{readable(settings.data.visibility)}</Chip>
            </div>
          </Field>
        </div>
      </Card>
      <div className="scroll-thin overflow-x-auto"><Segmented<Tab>
        label="Operations view"
        value={tab}
        onChange={setTab}
        options={[
          ["run", <Tab icon={<Play size={14} />} label="Validate and run" />],
          ["jobs", <Tab icon={<ListChecks size={14} />} label="Jobs" />],
          ["compare", <Tab icon={<GitCompare size={14} />} label="Compare" />],
          ["trace", <Tab icon={<Sigma size={14} />} label="Trace" />],
          ["approvals", <Tab icon={<Stamp size={14} />} label="Approvals" />],
          ...(agents ? [["agents", <Tab icon={<Bot size={14} />} label="Agent decisions" />] as [Tab, ReactNode]] : []),
        ]}
      /></div>
      {tab === "run" && <RunTab places={places} onLaunched={chooseJob} />}
      {tab === "jobs" && <JobsTab places={places} jobs={jobs} chosen={chosen} setJobId={setJobId} />}
      {tab === "compare" && <CompareTab places={places} jobId={chosen} jobs={jobs.data?.rows ?? []} />}
      {tab === "trace" && <TraceTab places={places} jobId={chosen} firstMeasure={settings.data.first_measure} />}
      {tab === "approvals" && <ApprovalsTab places={places} />}
      {tab === "agents" && <Suspense fallback={<Spinner label="Loading the decisions" />}><AgentDecisions /></Suspense>}
    </div>
  );
}

interface Places {
  store: string;
  register: string;
}

/** A folder to type: it is used on Enter or when the field is left, not on every key. */
function Place({ value, onCommit }: { value: string; onCommit: (value: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const commit = () => (text.trim() === value ? setText(value) : onCommit(text.trim()));
  return <Input value={text} onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && commit()} title={value} />;
}

const online = (state: { state: string }) => state.state === "online";

type Mode = "governed" | "research" | "plain";

/** Launch the run being set up, with the digest that was approved, or another run file. */
export function RunTab({ places, onLaunched }: { places: Places; onLaunched: (id: string) => void }) {
  const [source, setSource] = useState<"scope" | "file">("scope");
  return (
    <div className="flex flex-col gap-3">
      <Segmented
        label="What to launch"
        value={source}
        onChange={setSource}
        options={[
          ["scope", "The run set up here"],
          ["file", "Another run file"],
        ]}
      />
      {source === "scope" ? <LaunchScope places={places} onLaunched={onLaunched} /> : <LaunchFile places={places} onLaunched={onLaunched} />}
    </div>
  );
}

function LaunchScope({ places, onLaunched }: { places: Places; onLaunched: (id: string) => void }) {
  const { workspace, runFile } = useStudio();
  const draft = useDraft();
  const book = useWorkspaces().data?.workspaces.find((w) => w.id === workspace)?.name;
  const found = useRunScope(workspace, runFile);
  const review = useReview((s) => s.show);
  const saved = useSaved()?.state === "saved";
  const connected = useConnection(online);
  const [mode, setMode] = useState<Mode>("governed");
  const [basis, setBasis] = useState("be");
  // Always the scope of the workspace and run file chosen now, never one kept from before.
  const scope = found.data?.scope ?? null;
  const approved = usable(scope) && saved && scope.approval ? scope : null;
  const nameless = mode === "governed" && !!approved && !approved.approval!.by;
  const launch = useMutation({
    mutationFn: () => submitScope(approved!.id, { ...places, digest: approved!.digest, setup: toSetup(workspace!, runFile!, draft), mode, basis: basis || null }),
    onSuccess: (r) => r.job_id && onLaunched(r.job_id),
    onError: () => void found.refetch(),
  });
  if (!workspace || !runFile) return <Notice>Choose a workspace and a run file in the bar above, or launch another run file.</Notice>;
  return (
    <Card
      title={`${book ?? workspace} · ${runFile}`}
      subtitle="The job runs exactly the scope you approved, with your changes. A governed job also needs an approved assumption set for its basis."
      actions={found.data && <ScopeState scope={scope} />}
    >
      {found.error && <Unread what="The scope" error={found.error} retry={found.refetch} busy={found.isFetching} />}
      {scope?.stale.map((line) => <Notice key={line} tone="warn" className="mb-3">{line}</Notice>)}
      {approved && <ScopeFacts body={approved.scope} digest={approved.digest} />}
      <LaunchChoices mode={mode} setMode={setMode} basis={basis} setBasis={setBasis} />
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button icon={<ShieldCheck size={15} />} variant={approved && !nameless ? "secondary" : "primary"} disabled={!saved} onClick={review}>
          {approved ? "Review again" : "Check and approve"}
        </Button>
        <Button variant={approved && !nameless ? "primary" : "secondary"} icon={<Play size={15} />} disabled={!approved || nameless || !connected} busy={launch.isPending} onClick={() => launch.mutate()}>
          Launch job
        </Button>
        <span className="type-small text-text-2">
          {nameless ? "A governed job needs a name on its approval." : approved ? `Approved${approved.approval!.by ? ` by ${approved.approval!.by}` : ""}.` : "Approve the scope before launching."}
        </span>
      </div>
      {launch.error && <Notice tone="error" className="mt-3">{message(launch.error)}</Notice>}
      {launch.data && !launch.data.job_id && <Notice tone="error" className="mt-3">{launch.data.message}</Notice>}
    </Card>
  );
}

function LaunchFile({ places, onLaunched }: { places: Places; onLaunched: (id: string) => void }) {
  const [file, setFile] = useState("");
  const [root, setRoot] = useState("");
  const [mode, setMode] = useState<Mode>("governed");
  const [basis, setBasis] = useState("be");
  const connected = useConnection(online);
  const validate = useMutation({
    mutationFn: () => post<{ ok: boolean; lines: string[]; assumptions: string[] }>("/api/operator/validate", { ...places, run_file: file, root: root || null }),
  });
  const launch = useMutation({
    mutationFn: () => post<{ job_id: string | null; message: string }>("/api/operator/jobs", { ...places, run_file: file, root: root || null, mode, basis: basis || null }),
    onSuccess: (r) => r.job_id && onLaunched(r.job_id),
  });
  // What was found holds for the file it was found in, so it goes when another is typed.
  const change = (set: (value: string) => void) => (e: { target: { value: string } }) => {
    set(e.target.value);
    validate.reset();
    launch.reset();
  };
  return (
    <Card title="Another run file" subtitle="The file as it is on disk, without changes made in the studio. Validate checks its settings, inputs and tables, as avk check does. A governed job also needs an approved assumption set for its basis.">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Run file">
          <Input value={file} onChange={change(setFile)} placeholder="The full path of the file" />
        </Field>
        <Field label="Root folder" hint="Optional: where relative paths start">
          <Input value={root} onChange={change(setRoot)} />
        </Field>
      </div>
      <LaunchChoices mode={mode} setMode={setMode} basis={basis} setBasis={setBasis} />
      <div className="mt-4 flex flex-wrap gap-2">
        <Button icon={<ShieldCheck size={15} />} disabled={!file.trim() || !connected} busy={validate.isPending} onClick={() => validate.mutate()}>
          Validate
        </Button>
        <Button variant="primary" icon={<Play size={15} />} disabled={!file.trim() || !connected} busy={launch.isPending} onClick={() => launch.mutate()}>
          Launch job
        </Button>
      </div>
      {validate.error && <Notice tone="error" className="mt-3">{message(validate.error)}</Notice>}
      {validate.data && (
        <div className="mt-3 flex flex-col gap-2">
          <Notice tone={validate.data.ok ? "ok" : "error"}><Lines of={validate.data.lines} /></Notice>
          {!!validate.data.assumptions.length && <Notice><Lines of={validate.data.assumptions} /></Notice>}
        </div>
      )}
      {launch.error && <Notice tone="error" className="mt-3">{message(launch.error)}</Notice>}
      {launch.data && !launch.data.job_id && <Notice tone="error" className="mt-3">{launch.data.message}</Notice>}
    </Card>
  );
}

const Lines = ({ of }: { of: string[] }) => <>{of.map((line, i) => <div key={i}>{line}</div>)}</>;

function LaunchChoices({ mode, setMode, basis, setBasis }: { mode: Mode; setMode: (mode: Mode) => void; basis: string; setBasis: (basis: string) => void }) {
  return (
    <div className="mt-4 flex flex-col gap-3">
      <div>
        <div className="type-caption mb-1.5 text-text-2" id="run-as">
          Run as
        </div>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-3" role="radiogroup" aria-labelledby="run-as" onKeyDown={radioKeys}>
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={mode === m.id}
              tabIndex={mode === m.id ? 0 : -1}
              onClick={() => setMode(m.id)}
              className={cn(
                "flex items-start gap-3 rounded-xl border p-3 text-left transition",
                mode === m.id ? "border-accent bg-accent-soft/60 ring-1 ring-accent" : "border-border bg-surface hover:bg-surface-2",
              )}
            >
              <span className={cn("grid size-9 shrink-0 place-items-center rounded-lg", m.tone)}>
                <m.icon size={17} />
              </span>
              <span>
                <span className="block font-semibold">{m.label}</span>
                <span className="type-caption block font-normal text-text-2">{m.text}</span>
              </span>
            </button>
          ))}
        </div>
      </div>
      <Field label="Basis" hint="For governed and research jobs" className="max-w-xs">
        <Select value={basis} onChange={setBasis} options={BASIS_OPTIONS} disabled={mode === "plain"} />
      </Field>
    </div>
  );
}

const BAR: Record<string, string> = { ok: "bg-pos", bad: "bg-neg", warn: "bg-signal", neutral: "bg-border-strong", live: "progress-live bg-accent" };

function JobsTab({ places, jobs, chosen, setJobId }: { places: Places; jobs: UseQueryResult<Rows>; chosen: string | null; setJobId: (id: string) => void }) {
  const client = useQueryClient();
  const ids = (jobs.data?.rows ?? []).map((row) => String(row[0]));
  const job = useOperatorJob(chosen, places);
  const act = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "resume" | "cancel" }) => post(`/api/operator/jobs/${id}/${action}${qs({ store: places.store })}`, {}),
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ["operator-jobs"] });
      return client.invalidateQueries({ queryKey: ["operator-job"] });
    },
  });
  if (!jobs.data && !chosen) return jobs.error ? <Unread what="The job store" error={jobs.error} retry={jobs.refetch} busy={jobs.isFetching} /> : <Spinner label="Loading the jobs" />;
  if (!chosen) return <Card><Empty icon={<ListChecks size={30} />} title="No jobs in this store yet">Launch one under Validate and run, or with avk job submit.</Empty></Card>;
  const info = job.data;
  const askCancel = async () => {
    if (await confirmed({ title: "Cancel this job?", body: `Job ${chosen} stops where it is. Its results are not complete, and it cannot be resumed.`, action: "Cancel the job", danger: true })) act.mutate({ id: chosen, action: "cancel" });
  };
  return (
    <div className="flex flex-col gap-4">
      <Card title="Job" icon={<ListChecks size={16} />} actions={<Select label="Job" className="w-[22rem] max-w-full" value={chosen} onChange={setJobId} options={ids.includes(chosen) ? ids : [chosen, ...ids]} />}>
        {!info && (job.error ? <Unread what="This job" error={job.error} retry={job.refetch} busy={job.isFetching} /> : <Spinner label="Loading the job" />)}
        {info && (
          <div className="flex flex-col gap-3">
            <Stages info={info} />
            <div className="h-2.5 overflow-hidden rounded-full bg-surface-2" role="progressbar" aria-label="Progress of the job" aria-valuenow={Math.round(info.fraction * 100)}>
              <div className={cn("h-full rounded-full transition-[width] duration-500", BAR[statusOf(info.state).tone] ?? BAR.neutral)} style={{ width: `${Math.max(4, Math.round(info.fraction * 100))}%` }} />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <StatusChip status={info.state} />
              <span className="type-small text-text-2">{info.text}</span>
            </div>
            {!!info.governance.length && (
              <div className="flex flex-col gap-1">
                {info.governance.map((line, i) => (
                  <div key={i} className={cn("type-small", line.startsWith("Problem") ? "text-neg" : "text-text-2")}>{line}</div>
                ))}
              </div>
            )}
            {(info.state === "interrupted" || !info.done) && (
              <div className="flex gap-2">
                {info.state === "interrupted" && <Button icon={<RotateCw size={14} />} busy={act.isPending} onClick={() => act.mutate({ id: chosen, action: "resume" })}>Resume</Button>}
                {!info.done && <Button variant="danger" icon={<Ban size={14} />} busy={act.isPending} onClick={() => void askCancel()}>Cancel the job</Button>}
              </div>
            )}
            {act.error && act.variables?.id === chosen && <Notice tone="error">{message(act.error)}</Notice>}
          </div>
        )}
      </Card>
      {jobs.data && (
        <Card title="All jobs" subtitle="Choose a row to see its progress" padded={false}>
          <SimpleTable data={jobs.data} what="jobs" onRow={(row) => setJobId(String(row[0]))} chosen={chosen} />
        </Card>
      )}
    </div>
  );
}

function useOperatorJob(id: string | null, places: Places) {
  return useQuery({
    queryKey: ["operator-job", id, places.store, places.register],
    queryFn: () => request<JobInfo>(`/api/operator/jobs/${id}${qs({ store: places.store, register: places.register })}`),
    enabled: !!id,
    refetchInterval: (query) => (query.state.data?.done || refused(query.state.error) ? false : 2000),
  });
}

/** The first measure, base to shock, with the change in money and per cent. */
function Delta({ head }: { head: NonNullable<Comparison["headline"]> }) {
  const pct = head.base && head.change !== null ? (head.change / Math.abs(head.base)) * 100 : null;
  const money = (value: number | null) => fmtCell(value, (v) => fmtNumber(v, 2));
  return (
    <div className="rounded-xl border border-border bg-surface p-5 shadow-[var(--shadow-1)]">
      <div className="type-subhead" title={variableHint(head.measure)}>{columnLabel(head.measure)}</div>
      <div className="mt-3 flex flex-wrap items-end gap-x-6 gap-y-3">
        <div>
          <div className="type-caption text-text-2">Base</div>
          <div className="type-figure text-[28px] leading-9">{money(head.base)}</div>
        </div>
        <ArrowRight size={20} className="mb-2 text-text-3" aria-hidden="true" />
        <div>
          <div className="type-caption text-text-2">Shock</div>
          <div className="type-figure text-[28px] leading-9">{money(head.shock)}</div>
        </div>
        <div className="ml-auto rounded-lg bg-surface-2 px-4 py-2">
          <div className="type-caption text-text-2">Change</div>
          <div className="type-figure text-[20px] leading-7">
            {money(head.change)}
            {pct !== null && <span className="ml-2 text-[14px] text-text-2">{fmtPct(pct, 1)}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}

/** What stands in for Compare and Trace until the chosen job has results to read. */
function NeedJob({ jobId, job }: { jobId: string | null; job: UseQueryResult<JobInfo> }) {
  if (!jobId) return <Card><Empty icon={<ListChecks size={30} />} title="No job chosen">Choose a job under Jobs first.</Empty></Card>;
  if (!job.data) return job.error ? <Unread what={`Job ${jobId}`} error={job.error} retry={job.refetch} busy={job.isFetching} /> : <Spinner label="Loading the job" />;
  if (!job.data.done) return <Notice>Job {jobId} is under way. This opens when it has completed.</Notice>;
  return <Notice tone="warn">Job {jobId} has no complete results ({statusOf(job.data.state).label.toLowerCase()}). Choose a completed job under Jobs.</Notice>;
}

const warnings = (lines: string[]) => lines.filter((line) => /^(STALE|Warning)/.test(line));

function CompareTab({ places, jobId, jobs }: { places: Places; jobId: string | null; jobs: unknown[][] }) {
  const job = useOperatorJob(jobId, places);
  const scenarios = job.data?.scenarios ?? [];
  const others = jobs.filter((row) => row[0] !== jobId && row[1] === "succeeded").map((row) => String(row[0]));
  const [picked, setOther] = useState("");
  const other = others.includes(picked) ? picked : "";
  const [from, setBase] = useState("Base");
  const base = scenarios.includes(from) ? from : scenarios[0] ?? "Base";
  const [shock, setShock] = useState("");
  const [step, setStep] = useState(1);
  const [changedOnly, setChangedOnly] = useState(true);
  const shocks = other ? ["Base"] : scenarios.filter((name) => name !== base);
  const shockCase = shocks.includes(shock) ? shock : shocks[0] ?? "";
  const body = { ...places, job_id: jobId, other: other || null, base_scenario: base, shock_scenario: shockCase || null, step, changed_only: changedOnly };
  const compare = useQuery({
    queryKey: ["operator-compare", body],
    queryFn: () => post<Comparison>("/api/operator/compare", body),
    enabled: !!jobId && job.data?.state === "succeeded" && (!!other || !!shockCase),
    retry: false,
  });
  if (!jobId || job.data?.state !== "succeeded") return <NeedJob jobId={jobId} job={job} />;
  const head = compare.data?.headline;
  return (
    <div className="flex flex-col gap-4">
      <Card title={`Compare job ${jobId}`}>
        <div className="grid gap-3 sm:grid-cols-2 @5xl/main:grid-cols-4">
          <Field label="Shock job">
            <Select value={other} onChange={setOther} options={[["", "A scenario of this job"], ...others.map((id): [string, string] => [id, id])]} />
          </Field>
          <Field label="Base scenario">
            <Select value={base} onChange={setBase} options={scenarios} />
          </Field>
          <Field label="Shock scenario">
            <Select value={shockCase} onChange={setShock} options={shocks.length ? shocks : [["", "No other scenario"]]} />
          </Field>
          <Field label="Projection step" hint="1 is the valuation date, 2 a month later">
            <NumberInput value={step} min={0} step={1} onChange={(v) => setStep(Math.max(0, Math.round(v ?? 0)))} />
          </Field>
        </div>
        <div className="mt-3">
          <Toggle checked={changedOnly} onChange={setChangedOnly} label="Hide measures that are zero in both" />
        </div>
      </Card>
      {!other && !shockCase && <Notice>This job has one scenario, so there is nothing to compare within it. Choose another job as the shock job.</Notice>}
      {compare.isFetching && !compare.data && <Spinner label="Comparing" />}
      {compare.error && <Notice tone="error">{message(compare.error)}</Notice>}
      {compare.data && (
        <>
          {warnings(compare.data.lines).map((line) => <Notice key={line} tone="warn">{line.replace(/^STALE: i/, "I").replace(/^Warning: /, "")}</Notice>)}
          <Notice><Lines of={compare.data.lines.filter((line) => !warnings([line]).length)} /></Notice>
          {head && <Delta head={head} />}
          <Card title="All measures" padded={false}>
            <SimpleTable data={compare.data.table} what="measures" />
          </Card>
        </>
      )}
    </div>
  );
}

function TraceTab({ places, jobId, firstMeasure }: { places: Places; jobId: string | null; firstMeasure: string }) {
  const job = useOperatorJob(jobId, places);
  const products = job.data?.products ?? [];
  const [product, setProduct] = useState("");
  const chosenProduct = products.includes(product) ? product : products[0] ?? "";
  const measures = useQuery({
    queryKey: ["operator-measures", chosenProduct],
    queryFn: () => request<{ measures: string[]; default: string | null }>(`/api/operator/measures${qs({ product: chosenProduct })}`),
    enabled: !!chosenProduct,
    staleTime: Infinity,
  });
  const [picked, setScenario] = useState("Base");
  const scenarios = job.data?.scenarios ?? [];
  const scenario = scenarios.includes(picked) ? picked : scenarios[0] ?? "Base";
  const [measure, setMeasure] = useState("");
  const [step, setStep] = useState(1);
  const [policy, setPolicy] = useState("");
  const names = measures.data?.measures ?? [];
  const chosenMeasure = names.includes(measure) ? measure : measures.data?.default ?? firstMeasure;
  const body = { ...places, job_id: jobId, product: chosenProduct, measure: chosenMeasure, scenario, step, policy: policy.trim() || null };
  const trace = useMutation({ mutationFn: (asked: typeof body) => post<Trace>("/api/operator/trace", asked) });
  // A trace answers the choices it was asked with; once they change it is neither shown nor recorded.
  const current = JSON.stringify(trace.variables) === JSON.stringify(body);
  const traced = current ? trace.data : undefined;
  const record = useMutation({
    mutationFn: async () => {
      const response = await fetch("/api/operator/record", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...places, job_id: jobId, trace: traced ? body : null }),
      });
      const text = await response.text();
      if (!response.ok) throw new Error((JSON.parse(text) as { detail?: string }).detail ?? "The run record could not be made.");
      download(`${jobId}-record.json`, text, "application/json");
    },
  });
  if (!jobId || job.data?.state !== "succeeded") return <NeedJob jobId={jobId} job={job} />;
  return (
    <div className="flex flex-col gap-4">
      <Card
        title={`Trace an amount in job ${jobId}`}
        subtitle="The formula, its inputs and tables, and the policies that sum to the amount, as far as the policy visibility allows"
        actions={
          <Button size="sm" icon={<Download size={13} />} busy={record.isPending} onClick={() => record.mutate()} title="The redacted record of this job, with the trace shown below if there is one">
            Run record
          </Button>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2 @5xl/main:grid-cols-6">
          <Field label="Product">
            <Select value={chosenProduct} onChange={setProduct} options={products.map((code): [string, string] => [code, productLabel(code)])} />
          </Field>
          <Field label="Scenario">
            <Select value={scenario} onChange={setScenario} options={job.data.scenarios} />
          </Field>
          <Field label="Measure" className="sm:col-span-2">
            <Select value={chosenMeasure} onChange={setMeasure} options={(names.length ? names : [chosenMeasure]).map((name): [string, string] => [name, columnLabel(name)])} />
          </Field>
          <Field label="Projection step">
            <NumberInput value={step} min={0} step={1} onChange={(v) => setStep(Math.max(0, Math.round(v ?? 0)))} />
          </Field>
          <Field label="Policy number" hint="Optional">
            <Input value={policy} onChange={(e) => setPolicy(e.target.value)} />
          </Field>
        </div>
        <div className="mt-3">
          <Button variant="primary" busy={trace.isPending} disabled={!chosenMeasure || !chosenProduct} onClick={() => trace.mutate(body)}>
            Trace
          </Button>
        </div>
        {measures.error && <Notice tone="error" className="mt-3">The measures could not be read. {message(measures.error)}</Notice>}
        {record.error && <Notice tone="error" className="mt-3">{message(record.error)}</Notice>}
      </Card>
      {trace.isPending && <Spinner label="Tracing" />}
      {!current && trace.data && <Notice>The choices have changed since the last trace. Press Trace to see the new one.</Notice>}
      {current && trace.error && <Notice tone="error">{message(trace.error)}</Notice>}
      {traced && (
        <TracedAmount trace={traced.trace} />
      )}
      {traced?.policies && (
        <Card title="Policies" padded={false}>
          <SimpleTable data={traced.policies} what="policies" />
        </Card>
      )}
    </div>
  );
}

function TracedAmount({ trace }: { trace: Trace["trace"] }) {
  const { dictionary: facts } = trace;
  const tables = Object.entries(trace.tables).sort(([a], [b]) => a.localeCompare(b));
  // `net_reserve_pp@reserving` is the net reserve per policy on the reserving basis.
  const inputs = [...new Map(trace.dependencies.map((name) => [name, columnLabel(name.replace("@", "_"))])).entries()];
  const missing = trace.policies_missing ?? 0;
  const left = trace.reproduced === null || trace.value === null ? null : residual(trace.value - trace.reproduced, trace.value);
  return (
    <Card title={<span title={variableHint(trace.measure)}>{columnLabel(trace.measure)}</span>} subtitle={`${productLabel(trace.product)}, ${caseLabel(trace.side.scenario)}, ${fmtAfter(trace.step)}`} icon={<Sigma size={16} />}>
      <div className="flex flex-col gap-4">
        <div>
          <div className="type-figure text-[26px] leading-8">{trace.value === null ? "Blank" : fmtNumber(trace.value)}</div>
          <div className="type-small mt-1 text-text-2">
            {[facts.Units && `In ${inCurrency(facts.Units, trace.currency)}`, facts.Kind, facts.Sign && `sign: ${facts.Sign}`].filter(Boolean).join(" · ")}
          </div>
        </div>
        {trace.reproduced !== null && (
          <div className="flex items-center gap-2">
            {left === 0 ? <CheckCircle2 size={15} className="shrink-0 text-accent" aria-hidden="true" /> : <CircleAlert size={15} className="shrink-0 text-warn" aria-hidden="true" />}
            <span>
              The {fmtNumber((trace.policy_count ?? 0) - missing, 0)} policy values add up to <b>{fmtNumber(trace.reproduced)}</b>.
              {left === null ? " The amount is blank, so they cannot be checked against it." : left !== 0 && <> Unresolved: <b>{fmtNumber(left)}</b>.</>}
              {missing > 0 && ` ${fmtNumber(missing, 0)} ${missing === 1 ? "policy has" : "policies have"} no value and ${missing === 1 ? "is" : "are"} not in the sum.`}
            </span>
          </div>
        )}
        {(trace.description || trace.expression) && (
          <section className="flex flex-col gap-1.5">
            <h3 className="font-semibold">Formula</h3>
            {trace.description && <p>{prose(trace.description)}</p>}
            {trace.expression && (
              <details>
                <summary className="type-small cursor-pointer text-text-2">Formula as written in the code</summary>
                <code className="type-small mt-2 block overflow-x-auto rounded-md bg-surface-2 p-2 whitespace-pre-wrap">{facts.Owner} = {trace.expression}</code>
              </details>
            )}
          </section>
        )}
        {inputs.length > 0 && <Names title="Uses" items={inputs.map(([name, label]) => [label, variableHint(name)])} />}
        {tables.length > 0 && <Names title="Tables it looks up" items={tables.map(([name, sha]) => [tableLabel(name), `${variableHint(name)}\nContent (SHA-256): ${sha}`])} />}
        {facts.Aggregation && <p className="type-small text-text-2">How to combine: {facts.Aggregation}</p>}
        {trace.notes.length > 0 && <Notice>{trace.notes.map((note) => <div key={note}>{note.charAt(0).toUpperCase() + note.slice(1)}</div>)}</Notice>}
      </div>
    </Card>
  );
}

function Names({ title, items }: { title: string; items: [string, string][] }) {
  return (
    <section className="flex flex-col gap-1.5">
      <h3 className="font-semibold">{title}</h3>
      <div className="flex flex-wrap gap-1.5">
        {items.map(([label, hint]) => (
          <span key={hint} title={hint} className="type-small rounded-full border border-border bg-surface-2 px-2.5 py-1">{label}</span>
        ))}
      </div>
    </section>
  );
}

function ApprovalsTab({ places }: { places: Places }) {
  const client = useQueryClient();
  const history = useQuery({ queryKey: ["operator-approvals", places.register], queryFn: () => request<Rows>(`/api/operator/approvals${qs({ register: places.register })}`) });
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [by, setBy] = useState("");
  const [products, setProducts] = useState("TERM");
  const [bases, setBases] = useState(["be"]);
  const [start, setStart] = useState("2025-01-01");
  const [supersedes, setSupersedes] = useState("");
  const [decision, setDecision] = useState("");
  const [revokedBy, setRevokedBy] = useState("");
  const [reason, setReason] = useState("");
  const refresh = () => client.invalidateQueries({ queryKey: ["operator-approvals"] });
  const approve = useMutation({
    mutationFn: () =>
      post<{ message: string }>("/api/operator/approvals", {
        register: places.register,
        target,
        by,
        name: name || null,
        products: list(products),
        bases,
        effective_from: start,
        supersedes: supersedes || null,
      }),
    // An emptied form cannot record the same decision twice.
    onSuccess: () => {
      setTarget("");
      setName("");
      setSupersedes("");
      return refresh();
    },
  });
  const revoke = useMutation({
    mutationFn: () => post<{ message: string }>("/api/operator/approvals/revoke", { register: places.register, decision_id: decision, by: revokedBy, reason }),
    onSuccess: () => {
      setDecision("");
      setReason("");
      return refresh();
    },
  });
  const askRevoke = async () => {
    if (await confirmed({ title: "Revoke this approval?", body: `Decision ${decision} no longer allows governed jobs. The register keeps both decisions.`, action: "Revoke", danger: true })) revoke.mutate();
  };
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 @3xl/main:grid-cols-2">
        <Card title="Approve an assumption set" subtitle="For the products and bases below, from a first valuation date">
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Run file or assumption set fingerprint" className="md:col-span-2">
              <Input value={target} onChange={(e) => setTarget(e.target.value)} />
            </Field>
            <Field label="Set name" hint="For a new version">
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="Approver">
              <Input value={by} onChange={(e) => setBy(e.target.value)} />
            </Field>
            <Field label="Products" hint="Product codes such as TERM or CREDIT_LIFE, separated by commas">
              <Input value={products} onChange={(e) => setProducts(e.target.value)} />
            </Field>
            <fieldset>
              <legend className="type-caption mb-1 text-text-2">Bases</legend>
              <div className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-1">
                {BASIS_OPTIONS.map(([code, name]) => (
                  <label key={code} className="type-small flex cursor-pointer items-center gap-1.5">
                    <input type="checkbox" checked={bases.includes(code)} onChange={() => setBases(bases.includes(code) ? bases.filter((b) => b !== code) : [...bases, code])} />
                    {name}
                  </label>
                ))}
              </div>
            </fieldset>
            <Field label="First valuation date">
              <Input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
            </Field>
            <Field label="Replaces decision" hint="Optional: its decision ID">
              <Input value={supersedes} onChange={(e) => setSupersedes(e.target.value)} />
            </Field>
          </div>
          <Button className="mt-3" variant="primary" icon={<ShieldCheck size={15} />} disabled={!target.trim() || !by.trim() || !start || !list(products).length || !bases.length} busy={approve.isPending} onClick={() => approve.mutate()}>
            Approve
          </Button>
          {approve.error && <Notice tone="error" className="mt-3">{message(approve.error)}</Notice>}
          {approve.data && <Notice tone="ok" className="mt-3">{approve.data.message}</Notice>}
        </Card>
        <Card title="Revoke an approval" subtitle="The decision stays in the register, marked as revoked">
          <div className="grid gap-3">
            <Field label="Decision ID">
              <Input value={decision} onChange={(e) => setDecision(e.target.value)} />
            </Field>
            <Field label="Revoked by">
              <Input value={revokedBy} onChange={(e) => setRevokedBy(e.target.value)} />
            </Field>
            <Field label="Reason">
              <Input value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
          </div>
          <Button className="mt-3" variant="danger" icon={<ShieldX size={15} />} disabled={!decision.trim() || !revokedBy.trim() || !reason.trim()} busy={revoke.isPending} onClick={() => void askRevoke()}>
            Revoke
          </Button>
          {revoke.error && <Notice tone="error" className="mt-3">{message(revoke.error)}</Notice>}
          {revoke.data && <Notice tone="ok" className="mt-3">{revoke.data.message}</Notice>}
        </Card>
      </div>
      <Card title="Register history" padded={false}>
        {history.data ? <SimpleTable data={history.data} what="decisions" /> : history.error ? <div className="p-4"><Unread what="The register" error={history.error} retry={history.refetch} busy={history.isFetching} /></div> : <Spinner label="Loading the register" />}
      </Card>
    </div>
  );
}

const MODES = [
  { id: "governed" as const, label: "Governed", icon: ShieldCheck, tone: "bg-pos-soft text-pos", text: "Only with an assumption set approved for the products, basis and date" },
  { id: "research" as const, label: "Research", icon: FlaskConical, tone: "bg-signal-soft text-warn", text: "Any assumption set. Marked as not for reporting everywhere it appears" },
  { id: "plain" as const, label: "Plain", icon: Play, tone: "bg-surface-2 text-text-2", text: "No check of the assumption set, as avk job submit runs it" },
];

function Tab({ icon, label }: { icon: ReactNode; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {icon}
      {label}
    </span>
  );
}

const STAGES = [
  { id: "queued", label: "Queued" },
  { id: "validating", label: "Validating" },
  { id: "projecting", label: "Projecting" },
  { id: "completed", label: "Written" },
];

/** Where a job is: queued, validating its inputs, projecting, and its tables written. */
function Stages({ info }: { info: JobInfo }) {
  const finished = info.state === "succeeded";
  const halted = info.done && !finished;
  const at = finished ? STAGES.length : Math.max(0, STAGES.findIndex((s) => s.id === (info.stage ?? info.state)));
  return (
    <ol className="flex flex-wrap items-center gap-2">
      {STAGES.map((stage, i) => {
        const done = i < at || finished;
        const current = !finished && i === at;
        return (
          <li key={stage.id} className="flex items-center gap-2">
            <span
              className={cn(
                "type-caption inline-flex h-7 items-center gap-1.5 rounded-full px-3",
                done && "bg-pos-soft text-pos",
                current && TONE_CLASS[halted ? statusOf(info.state).tone : "live"],
                !done && !current && "bg-surface-2 text-text-2",
              )}
            >
              {done ? <CheckCircle2 size={13} /> : current && !halted ? <Loader2 size={13} className="animate-spin" /> : <span className="size-1.5 rounded-full bg-current" />}
              {stage.label}
            </span>
            {i < STAGES.length - 1 && <span className={cn("h-px w-5", done ? "bg-pos" : "bg-border")} />}
          </li>
        );
      })}
    </ol>
  );
}

/** A table as the server sends it, with each column shown as what it holds. */
function SimpleTable({ data, what, onRow, chosen }: { data: Rows; what: string; onRow?: (row: unknown[]) => void; chosen?: string | null }) {
  if (!data.rows.length) return <div className="type-small px-4 py-6 text-center text-text-2">There are no {what} here yet.</div>;
  const numeric = data.columns.map((_, i) => data.rows.some((row) => typeof row[i] === "number"));
  const formats = data.columns.map((_, i) => columnFormat(data.rows.map((row) => row[i])));
  const cell = (value: unknown, i: number): ReactNode => {
    const column = data.columns[i];
    if (column === "Change_%") return fmtPct(value as number | null);
    if (numeric[i]) return <Num value={value} format={formats[i]} />;
    if (value === null || value === "") return "";
    if (column === "State") return <StatusChip status={String(value)} />;
    if (column === "Action") return readable(String(value));
    if (column === "Product") return productLabel(String(value));
    if (/^(Submitted|Recorded|Effective)$/.test(column)) return fmtTime(String(value));
    if (column === "Measure" || column === "Output")
      return <span title={variableHint(String(value))}>{columnLabel(String(value))}</span>;
    return String(value);
  };
  return (
    <div className="scroll-thin max-h-[60vh] overflow-auto">
      <table className="grid-table w-full">
        <thead>
          <tr>
            {data.columns.map((column, i) => (
              <th key={column} className={cn(numeric[i] && "num")}>{column === "Change_%" ? "Change %" : readable(column)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, i) => (
            <tr key={i} onClick={onRow ? () => onRow(row) : undefined} className={cn(onRow && "cursor-pointer", chosen !== undefined && String(row[0]) === chosen && "bg-accent-soft")}>
              {row.map((value, j) => (
                <td key={j} className={cn(numeric[j] && "num")}>
                  {onRow && j === 0 ? <button className="text-left font-medium hover:underline">{String(value)}</button> : cell(value, j)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
