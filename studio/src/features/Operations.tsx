import { type UseQueryResult, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Download, Play, RotateCw, ShieldCheck, ShieldX } from "lucide-react";
import { useEffect, useState } from "react";
import { post, qs, request, useWorkspaces } from "@/api/client";
import { Button, Card, Chip, Empty, Field, Input, Notice, NumberInput, PageHeader, Segmented, Select, Spinner, Stat, Toggle } from "@/components/ui";
import { cn, fmtNumber } from "@/lib/format";
import { useStudio } from "@/store/studio";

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
  lines: string[];
  policies: Rows | null;
}

type Tab = "run" | "jobs" | "compare" | "trace" | "approvals";

const message = (error: unknown) => (error instanceof Error ? error.message : String(error));
const list = (text: string) => text.split(",").map((item) => item.trim()).filter(Boolean);

export function OperationsScreen() {
  const settings = useQuery({ queryKey: ["operator-settings"], queryFn: () => request<Settings>("/api/operator/settings"), staleTime: Infinity });
  const [tab, setTab] = useState<Tab>("run");
  const [store, setStore] = useState("");
  const [register, setRegister] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  useEffect(() => {
    if (settings.data) {
      setStore((s) => s || settings.data.store);
      setRegister((r) => r || settings.data.register);
    }
  }, [settings.data]);
  const jobs = useQuery({
    queryKey: ["operator-jobs", store],
    queryFn: () => request<Rows>(`/api/operator/jobs${qs({ store })}`),
    enabled: !!store,
    refetchInterval: 3000,
  });
  if (!settings.data) return <Spinner label="Loading the operator settings" />;
  const places = { store, register };
  const ids = (jobs.data?.rows ?? []).map((row) => String(row[0]));
  const chosen = jobId && ids.includes(jobId) ? jobId : (ids[0] ?? null);
  const chooseJob = (id: string) => {
    setJobId(id);
    setTab("jobs");
  };
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Operations"
        subtitle="Run a book as a governed, research or plain job in the job store, watch it, compare base and shock, trace an amount to its policies and keep the approval register."
      />
      <Card>
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Job store" hint="AVK_JOB_STORE; the folder avk job uses">
            <Input value={store} onChange={(e) => setStore(e.target.value)} />
          </Field>
          <Field label="Approval register" hint="AVK_APPROVALS">
            <Input value={register} onChange={(e) => setRegister(e.target.value)} />
          </Field>
          <Field label="Policy visibility" hint="Set by AVK_OPERATOR_VISIBILITY when the studio starts">
            <div className="flex h-9 items-center">
              <Chip>{settings.data.visibility}</Chip>
            </div>
          </Field>
        </div>
      </Card>
      <Segmented<Tab>
        value={tab}
        onChange={setTab}
        options={[
          ["run", "Validate and run"],
          ["jobs", "Jobs"],
          ["compare", "Compare"],
          ["trace", "Trace"],
          ["approvals", "Approvals"],
        ]}
      />
      {tab === "run" && <RunTab places={places} onLaunched={chooseJob} />}
      {tab === "jobs" && <JobsTab places={places} jobs={jobs} chosen={chosen} setJobId={setJobId} />}
      {tab === "compare" && <CompareTab places={places} jobId={chosen} />}
      {tab === "trace" && <TraceTab places={places} jobId={chosen} firstMeasure={settings.data.first_measure} />}
      {tab === "approvals" && <ApprovalsTab places={places} />}
    </div>
  );
}

interface Places {
  store: string;
  register: string;
}

function RunTab({ places, onLaunched }: { places: Places; onLaunched: (id: string) => void }) {
  const { workspace, runFile } = useStudio();
  const workspaces = useWorkspaces();
  const folder = workspaces.data?.workspaces.find((w) => w.id === workspace)?.folder;
  const [file, setFile] = useState("");
  const [root, setRoot] = useState("");
  const [mode, setMode] = useState<"governed" | "research" | "plain">("governed");
  const [basis, setBasis] = useState("be");
  useEffect(() => {
    if (!file && folder && runFile) setFile(`${folder}/${runFile}`);
  }, [file, folder, runFile]);
  const validate = useMutation({
    mutationFn: () => post<{ ok: boolean; lines: string[]; assumptions: string[] }>("/api/operator/validate", { ...places, run_file: file, root: root || null }),
  });
  const launch = useMutation({
    mutationFn: () => post<{ job_id: string | null; message: string }>("/api/operator/jobs", { ...places, run_file: file, root: root || null, mode, basis: basis || null }),
  });
  return (
    <Card title="Validate and run" subtitle="Validate checks settings, inputs and tables as avk check does. A governed run is refused unless the assumption set is approved for the basis.">
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Run file" hint="Defaults to the run file chosen on Workspaces">
          <Input value={file} onChange={(e) => setFile(e.target.value)} placeholder="C:/books/term/run.json" />
        </Field>
        <Field label="Root folder (optional)">
          <Input value={root} onChange={(e) => setRoot(e.target.value)} />
        </Field>
        <Field label="Run as">
          <Segmented
            value={mode}
            onChange={setMode}
            options={[
              ["governed", "Governed"],
              ["research", "Research"],
              ["plain", "Plain"],
            ]}
          />
        </Field>
        <Field label="Basis" hint="For governed and research runs">
          <Input value={basis} onChange={(e) => setBasis(e.target.value)} disabled={mode === "plain"} />
        </Field>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button icon={<ShieldCheck size={15} />} disabled={!file} busy={validate.isPending} onClick={() => validate.mutate()}>
          Validate
        </Button>
        <Button variant="primary" icon={<Play size={15} />} disabled={!file} busy={launch.isPending} onClick={() => launch.mutate(undefined, { onSuccess: (r) => r.job_id && onLaunched(r.job_id) })}>
          Launch job
        </Button>
      </div>
      {validate.error && <Notice tone="error" className="mt-3">{message(validate.error)}</Notice>}
      {validate.data && (
        <div className="mt-3 flex flex-col gap-1.5">
          {validate.data.lines.map((line, i) => (
            <Notice key={i} tone={validate.data.ok ? "ok" : "error"}>{line}</Notice>
          ))}
          {validate.data.assumptions.map((line, i) => (
            <Notice key={`a${i}`}>{line}</Notice>
          ))}
        </div>
      )}
      {launch.error && <Notice tone="error" className="mt-3">{message(launch.error)}</Notice>}
      {launch.data && !launch.data.job_id && <Notice tone="error" className="mt-3">{launch.data.message}</Notice>}
    </Card>
  );
}

function JobsTab({ places, jobs, chosen, setJobId }: { places: Places; jobs: UseQueryResult<Rows>; chosen: string | null; setJobId: (id: string) => void }) {
  const client = useQueryClient();
  const ids = (jobs.data?.rows ?? []).map((row) => String(row[0]));
  const job = useJob(chosen, places);
  const act = useMutation({
    mutationFn: (action: "resume" | "cancel") => post(`/api/operator/jobs/${chosen}/${action}${qs({ store: places.store })}`, {}),
    onSettled: () => client.invalidateQueries({ queryKey: ["operator-job"] }),
  });
  if (jobs.error) return <Notice tone="error">{message(jobs.error)}</Notice>;
  if (!jobs.data) return <Spinner />;
  if (!ids.length) return <Card><Empty title="No jobs in this store yet">Launch one on Validate and run, or with avk job submit.</Empty></Card>;
  const info = job.data;
  return (
    <div className="flex flex-col gap-4">
      <Card title="Job" actions={<Select className="w-[22rem]" value={chosen ?? ""} onChange={setJobId} options={ids} />}>
        {job.error && <Notice tone="error">{message(job.error)}</Notice>}
        {info && (
          <div className="flex flex-col gap-3">
            <div className="flex items-center gap-3">
              <Chip status={info.state}>{info.state}</Chip>
              <span className="type-small text-text-2">{info.text}</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-surface-2">
              <div className={cn("h-full rounded-full", info.state === "failed" ? "bg-neg" : "bg-accent")} style={{ width: `${Math.round(info.fraction * 100)}%` }} />
            </div>
            <div className="flex flex-col gap-1">
              {info.governance.map((line, i) => (
                <div key={i} className={cn("type-small", line.startsWith("Problem") ? "text-neg" : "text-text-2")}>{line}</div>
              ))}
            </div>
            <div className="flex gap-2">
              {info.state === "interrupted" && <Button icon={<RotateCw size={14} />} busy={act.isPending} onClick={() => act.mutate("resume")}>Resume</Button>}
              {!info.done && <Button variant="danger" icon={<Ban size={14} />} busy={act.isPending} onClick={() => act.mutate("cancel")}>Cancel</Button>}
            </div>
            {act.error && <Notice tone="error">{message(act.error)}</Notice>}
          </div>
        )}
      </Card>
      <Card title="Every job" padded={false}>
        <SimpleTable data={jobs.data} onRow={(row) => setJobId(String(row[0]))} active={chosen} />
      </Card>
    </div>
  );
}

function useJob(id: string | null, places: Places) {
  return useQuery({
    queryKey: ["operator-job", id, places.store, places.register],
    queryFn: () => request<JobInfo>(`/api/operator/jobs/${id}${qs({ store: places.store, register: places.register })}`),
    enabled: !!id,
    refetchInterval: (query) => (query.state.data?.done ? false : 2000),
  });
}

function NeedJob({ jobId, info }: { jobId: string | null; info: JobInfo | undefined }) {
  if (!jobId) return <Card><Empty title="Choose a job">Choose a job on the Jobs tab.</Empty></Card>;
  if (info && info.state !== "succeeded") return <Notice tone="warn">Job {jobId} is {info.state}: compare and trace read a succeeded job.</Notice>;
  return <Spinner />;
}

function CompareTab({ places, jobId }: { places: Places; jobId: string | null }) {
  const job = useJob(jobId, places);
  const scenarios = job.data?.scenarios ?? [];
  const [other, setOther] = useState("");
  const [base, setBase] = useState("Base");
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
  if (!jobId || job.data?.state !== "succeeded") return <NeedJob jobId={jobId} info={job.data} />;
  const head = compare.data?.headline;
  return (
    <div className="flex flex-col gap-4">
      <Card title={`Compare job ${jobId}`}>
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Shock job" hint="Blank: a case of this job">
            <Input value={other} onChange={(e) => setOther(e.target.value)} />
          </Field>
          <Field label="Base scenario">
            <Select value={base} onChange={setBase} options={scenarios} />
          </Field>
          <Field label="Shock scenario">
            <Select value={shockCase} onChange={setShock} options={shocks.length ? shocks : [["", "No other scenario"]]} />
          </Field>
          <Field label="Projection step" hint="1 is the valuation-date row">
            <NumberInput value={step} min={0} step={1} onChange={(v) => setStep(Math.max(0, Math.round(v ?? 0)))} />
          </Field>
        </div>
        <div className="mt-3">
          <Toggle checked={changedOnly} onChange={setChangedOnly} label="Hide measures that are zero in both" />
        </div>
      </Card>
      {compare.isFetching && !compare.data && <Spinner label="Comparing" />}
      {compare.error && <Notice tone="error">{message(compare.error)}</Notice>}
      {compare.data && (
        <>
          <div className="flex flex-col gap-1.5">
            {compare.data.lines.map((line, i) => (
              <Notice key={i} tone={line.startsWith("STALE") || line.startsWith("Warning") ? "warn" : "info"}>{line}</Notice>
            ))}
          </div>
          {head && (
            <div className="grid gap-3 md:grid-cols-3">
              <Stat label={`${head.measure} · base`} value={fmtNumber(head.base, 2)} />
              <Stat label={`${head.measure} · shock`} value={fmtNumber(head.shock, 2)} />
              <Stat label="Change" value={fmtNumber(head.change, 2)} tone={head.change && head.change < 0 ? "neg" : "pos"} />
            </div>
          )}
          <Card title="Every measure" padded={false}>
            <SimpleTable data={compare.data.table} />
          </Card>
        </>
      )}
    </div>
  );
}

function TraceTab({ places, jobId, firstMeasure }: { places: Places; jobId: string | null; firstMeasure: string }) {
  const job = useJob(jobId, places);
  const products = job.data?.products ?? [];
  const [product, setProduct] = useState("");
  const chosenProduct = products.includes(product) ? product : products[0] ?? "";
  const measures = useQuery({
    queryKey: ["operator-measures", chosenProduct],
    queryFn: () => request<{ measures: string[]; default: string | null }>(`/api/operator/measures${qs({ product: chosenProduct })}`),
    enabled: !!chosenProduct,
    staleTime: Infinity,
  });
  const [scenario, setScenario] = useState("Base");
  const [measure, setMeasure] = useState("");
  const [step, setStep] = useState(1);
  const [policy, setPolicy] = useState("");
  const names = measures.data?.measures ?? [];
  const chosenMeasure = names.includes(measure) ? measure : measures.data?.default ?? firstMeasure;
  const body = { ...places, job_id: jobId, product: chosenProduct, measure: chosenMeasure, scenario, step, policy: policy || null };
  const trace = useMutation({ mutationFn: () => post<Trace>("/api/operator/trace", body) });
  const record = useMutation({
    mutationFn: async () => {
      const response = await fetch("/api/operator/record", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...places, job_id: jobId, trace: trace.data ? body : null }),
      });
      if (!response.ok) throw new Error((await response.json()).detail ?? "Request failed");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `${jobId}-record.json`;
      link.click();
      URL.revokeObjectURL(url);
    },
  });
  if (!jobId || job.data?.state !== "succeeded") return <NeedJob jobId={jobId} info={job.data} />;
  return (
    <div className="flex flex-col gap-4">
      <Card
        title={`Trace an amount in job ${jobId}`}
        subtitle="The formula, its inputs and tables, and the policies that sum to the amount (as the policy visibility allows)."
        actions={
          <Button size="sm" icon={<Download size={13} />} busy={record.isPending} onClick={() => record.mutate()} title="The job's redacted run record, with this trace once one is shown">
            Run record
          </Button>
        }
      >
        <div className="grid gap-3 md:grid-cols-5">
          <Field label="Product">
            <Select value={chosenProduct} onChange={setProduct} options={products} />
          </Field>
          <Field label="Scenario">
            <Select value={scenario} onChange={setScenario} options={job.data.scenarios} />
          </Field>
          <Field label="Measure" className="md:col-span-2">
            <Select value={chosenMeasure} onChange={setMeasure} options={names.length ? names : [chosenMeasure]} />
          </Field>
          <Field label="Step">
            <NumberInput value={step} min={0} step={1} onChange={(v) => setStep(Math.max(0, Math.round(v ?? 0)))} />
          </Field>
          <Field label="Policy (optional)">
            <Input value={policy} onChange={(e) => setPolicy(e.target.value)} />
          </Field>
        </div>
        <div className="mt-3">
          <Button variant="primary" busy={trace.isPending} disabled={!chosenMeasure} onClick={() => trace.mutate()}>
            Trace
          </Button>
        </div>
        {record.error && <Notice tone="error" className="mt-3">{message(record.error)}</Notice>}
      </Card>
      {trace.error && <Notice tone="error">{message(trace.error)}</Notice>}
      {trace.data && (
        <Card title="Trace">
          <div className="flex flex-col gap-1">
            {trace.data.lines.map((line, i) => (
              <div key={i} className="type-small font-mono break-words">{line}</div>
            ))}
          </div>
        </Card>
      )}
      {trace.data?.policies && (
        <Card title="Policies" padded={false}>
          <SimpleTable data={trace.data.policies} />
        </Card>
      )}
    </div>
  );
}

function ApprovalsTab({ places }: { places: Places }) {
  const client = useQueryClient();
  const history = useQuery({ queryKey: ["operator-approvals", places.register], queryFn: () => request<Rows>(`/api/operator/approvals${qs({ register: places.register })}`) });
  const [target, setTarget] = useState("");
  const [name, setName] = useState("");
  const [by, setBy] = useState("");
  const [products, setProducts] = useState("TERM");
  const [bases, setBases] = useState("be");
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
        bases: list(bases),
        effective_from: start,
        supersedes: supersedes || null,
      }),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: () => post<{ message: string }>("/api/operator/approvals/revoke", { register: places.register, decision_id: decision, by: revokedBy, reason }),
    onSuccess: refresh,
  });
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Approve an assumption set" subtitle="The assumption set of a run file, or a digest, for products, bases and a first valuation date.">
          <div className="grid gap-3 md:grid-cols-2">
            <Field label="Run file or digest" className="md:col-span-2">
              <Input value={target} onChange={(e) => setTarget(e.target.value)} />
            </Field>
            <Field label="Set name" hint="For new versions">
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="Approver">
              <Input value={by} onChange={(e) => setBy(e.target.value)} />
            </Field>
            <Field label="Products" hint="Comma separated">
              <Input value={products} onChange={(e) => setProducts(e.target.value)} />
            </Field>
            <Field label="Bases" hint="Comma separated">
              <Input value={bases} onChange={(e) => setBases(e.target.value)} />
            </Field>
            <Field label="First valuation date">
              <Input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
            </Field>
            <Field label="Supersedes" hint="Decision ID, optional">
              <Input value={supersedes} onChange={(e) => setSupersedes(e.target.value)} />
            </Field>
          </div>
          <Button className="mt-3" variant="primary" icon={<ShieldCheck size={15} />} disabled={!target || !by} busy={approve.isPending} onClick={() => approve.mutate()}>
            Approve
          </Button>
          {approve.error && <Notice tone="error" className="mt-3">{message(approve.error)}</Notice>}
          {approve.data && <Notice tone="ok" className="mt-3">{approve.data.message}</Notice>}
        </Card>
        <Card title="Revoke an approval">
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
          <Button className="mt-3" variant="danger" icon={<ShieldX size={15} />} disabled={!decision || !revokedBy || !reason} busy={revoke.isPending} onClick={() => revoke.mutate()}>
            Revoke
          </Button>
          {revoke.error && <Notice tone="error" className="mt-3">{message(revoke.error)}</Notice>}
          {revoke.data && <Notice tone="ok" className="mt-3">{revoke.data.message}</Notice>}
        </Card>
      </div>
      <Card title="Register history" padded={false}>
        {history.error ? <Notice tone="error">{message(history.error)}</Notice> : history.data ? <SimpleTable data={history.data} /> : <Spinner />}
      </Card>
    </div>
  );
}

function SimpleTable({ data, onRow, active }: { data: Rows; onRow?: (row: unknown[]) => void; active?: string | null }) {
  if (!data.rows.length) return <div className="type-small p-4 text-text-2">No rows.</div>;
  return (
    <div className="scroll-thin max-h-[60vh] overflow-auto">
      <table className="grid-table w-full">
        <thead>
          <tr>
            {data.columns.map((column) => (
              <th key={column}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, i) => (
            <tr key={i} onClick={onRow ? () => onRow(row) : undefined} className={cn(onRow && "cursor-pointer", active !== undefined && String(row[0]) === active && "bg-accent-soft")}>
              {row.map((value, j) => (
                <td key={j} className={typeof value === "number" ? "num" : undefined}>
                  {typeof value === "number" ? fmtNumber(value) : value === null ? "–" : String(value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
