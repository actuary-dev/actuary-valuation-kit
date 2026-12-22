import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Check, FileJson, FileSpreadsheet, FolderOpen, FolderPlus, Link2Off, Play, ShieldCheck, SlidersHorizontal, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { post, request, useCatalog, useHealth, useJob, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import type { Job, Workspace } from "@/api/types";
import { Button, Card, Chip, Dialog, Empty, Field, Input, NumberInput, Notice, PageHeader, Select, Spinner, Toggle } from "@/components/ui";
import { cn, fmtSeconds, fmtTime, titleCase } from "@/lib/format";
import { navigate } from "@/shell/router";
import { draftChanges, useDraft, useStudio } from "@/store/studio";

// Each run type keeps one colour wherever it appears (chart slots, never status colours).
const RUN_TYPE_COLOUR: Record<string, string> = {
  Valuation: "var(--chart-1)",
  Sensitivities: "var(--chart-3)",
  StressCapital: "var(--chart-8)",
  IFRS17: "var(--chart-4)",
};

const RUN_TYPE_HELP: Record<string, string> = {
  Valuation: "Reserves, BEL, PVFP and capital by projection step; cases add sensitivities",
  Sensitivities: "Named cases with shocks and input overrides around the base",
  StressCapital: "Stress losses combined with correlations into capital and cost of capital",
  IFRS17: "GMM or VFA measurement by group; optional roll-forward from opening balances",
};

export function WorkspaceScreen() {
  const { workspace, runFile, setWorkspace, setRunFile, setOpenRun } = useStudio();
  const workspaces = useWorkspaces();
  const files = useRunFiles(workspace);
  const runs = useRuns();
  const [linking, setLinking] = useState(false);
  const [demo, setDemo] = useState(false);
  const client = useQueryClient();
  const unlink = useMutation({
    mutationFn: (id: string) => request(`/api/workspaces/${id}`, { method: "DELETE" }),
    onSuccess: (_, id) => {
      if (id === workspace) setWorkspace(null);
      client.invalidateQueries({ queryKey: ["workspaces"] });
    },
  });
  const list = workspaces.data?.workspaces ?? [];
  const recent = (runs.data?.runs ?? []).filter((r) => !workspace || r.workspace === workspace).slice(0, 12);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Workspaces"
        subtitle="A workspace is a folder of policy data, assumption tables and run files. The studio never changes it: every run writes edited copies into its own run folder."
        actions={
          <>
            <Button icon={<FolderPlus size={15} />} onClick={() => setLinking(true)}>
              Link a folder
            </Button>
            <Button variant="primary" icon={<Sparkles size={15} />} onClick={() => setDemo(true)}>
              New demo book
            </Button>
          </>
        }
      />
      <Journey runs={runs.data?.runs ?? []} />
      {!list.length && !workspaces.isLoading && (
        <Card>
          <Empty icon={<FolderOpen size={36} />} title="No workspace yet" action={<Button variant="primary" onClick={() => setDemo(true)}>Generate a demo book</Button>}>
            Generate an invented book for any product (term, riders, credit life, unit-linked or participating), or link a folder that already holds a run file.
          </Empty>
        </Card>
      )}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
        <div className="flex flex-col gap-2">
          {list.map((item) => (
            <WorkspaceCard key={item.id} item={item} active={item.id === workspace} onSelect={() => setWorkspace(item.id)} onUnlink={() => confirm(`Unlink ${item.name}? Its folder and runs stay on disk.`) && unlink.mutate(item.id)} />
          ))}
        </div>
        <div className="flex flex-col gap-5">
          {workspace && (
            <Card title="Run files" subtitle="Choose the run to start from. Every setting, table and parameter can then be changed before running.">
              {files.isLoading ? (
                <Spinner />
              ) : files.data?.run_files.length ? (
                <div className="grid grid-cols-2 gap-3 xl:grid-cols-3">
                  {files.data.run_files.map((f) => f.problem ? (
                    <div key={f.file} className="flex flex-col gap-1.5 rounded-lg border border-l-4 border-border border-l-neg p-3">
                      <div className="flex items-center gap-2">
                        <FileJson size={16} className="text-neg" aria-hidden="true" />
                        <span className="font-semibold">{f.file}</span>
                      </div>
                      <div><Chip status="failed">cannot be used</Chip></div>
                      <div className="type-caption font-normal break-words text-text-2">{f.problem}</div>
                    </div>
                  ) : (
                    <button
                      key={f.file}
                      onClick={() => {
                        setRunFile(f.file);
                        navigate("setup");
                      }}
                      style={{ borderLeftColor: RUN_TYPE_COLOUR[f.run_type ?? ""] ?? "var(--border-strong)" }}
                      className={cn("flex flex-col gap-1.5 rounded-lg border border-l-4 border-border p-3 text-left transition-shadow hover:bg-accent-soft/40 hover:shadow-[var(--shadow-2)]", runFile === f.file && "bg-accent-soft/60 ring-1 ring-accent")}
                    >
                      <div className="flex items-center gap-2">
                        <FileJson size={16} className="text-accent" />
                        <span className="font-semibold">{f.file}</span>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        <Chip>{f.run_type}</Chip>
                        {f.cases && <Chip>cases</Chip>}
                        {f.roll_forward && <Chip>roll-forward</Chip>}
                        {f.version === 2 && <Chip>version 2</Chip>}
                      </div>
                      <div className="type-caption font-normal text-text-2">
                        {f.products.map(titleCase).join(", ")} · valued {f.valuation_date}
                      </div>
                      <div className="type-caption font-normal text-text-3">{RUN_TYPE_HELP[f.run_type ?? ""] ?? ""}</div>
                    </button>
                  ))}
                </div>
              ) : (
                <Notice tone="warn">No run file found in this folder or one level below it. A run file is JSON or YAML and names a run type and its products.</Notice>
              )}
            </Card>
          )}
          <Card title="Recent runs" padded={false}>
            {recent.length ? (
              <table className="grid-table w-full">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Type</th>
                    <th>Products</th>
                    <th>Valued</th>
                    <th>Status</th>
                    <th>Started</th>
                    <th className="num">Time</th>
                  </tr>
                </thead>
                <tbody>
                  {recent.map((r) => (
                    <tr
                      key={r.id}
                      className="cursor-pointer"
                      onClick={() => {
                        setOpenRun(r.id);
                        navigate("results");
                      }}
                    >
                      <td className="font-medium">{r.label}</td>
                      <td>{r.run_type}</td>
                      <td>{r.products.join(", ")}</td>
                      <td>{r.valuation_date}</td>
                      <td>
                        <Chip status={r.status}>{r.status}</Chip>
                      </td>
                      <td>{fmtTime(r.created)}</td>
                      <td className="num">{fmtSeconds(r.seconds)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Empty icon={<Play size={28} />} title="No runs yet">
                Choose a run file, adjust it and press Run.
              </Empty>
            )}
          </Card>
        </div>
      </div>
      <LinkDialog open={linking} onClose={() => setLinking(false)} />
      <DemoDialog open={demo} onClose={() => setDemo(false)} />
    </div>
  );
}

function WorkspaceCard({ item, active, onSelect, onUnlink }: { item: Workspace; active: boolean; onSelect: () => void; onUnlink: () => void }) {
  const demo = item.origin.startsWith("demo:") ? item.origin.slice(5) : null;
  const monogram = (demo ?? item.name)
    .split(/[_\s-]+/)
    .map((word) => word[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();
  return (
    <div className={cn("group relative rounded-xl border border-border bg-surface p-3.5 shadow-[var(--shadow-1)] transition-shadow hover:shadow-[var(--shadow-2)]", active && "border-accent ring-1 ring-accent")}>
      <button className="flex w-full items-start gap-3 text-left" onClick={onSelect}>
        <div className={cn("grid size-10 shrink-0 place-items-center rounded-xl font-[family-name:var(--font-display)] text-[15px] font-semibold", active ? "bg-gradient-to-br from-accent-2 to-accent text-on-accent" : "bg-accent-soft text-accent-text")}>
          {monogram || <FolderOpen size={18} />}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 pr-16">
            <span className="truncate font-semibold">{item.name}</span>
            {active && (
              <span className="type-caption inline-flex shrink-0 items-center gap-1 rounded-full bg-signal-soft px-2 text-warn">
                <Check size={11} /> working on
              </span>
            )}
          </div>
          <div className="type-caption truncate font-mono font-normal text-text-3" title={item.folder}>
            {item.folder}
          </div>
          <div className="mt-1.5 flex gap-1">{demo ? <Chip>demo · {titleCase(demo)}</Chip> : <Chip>linked folder</Chip>}</div>
        </div>
      </button>
      <div className="absolute top-2 right-2 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
        <Button variant="ghost" size="sm" icon={<Link2Off size={13} />} onClick={onUnlink}>
          Unlink
        </Button>
      </div>
    </div>
  );
}

type StepState = "done" | "now" | "next";

/** The path through the studio and where you are on it: pick a book, shape the run, run and
 * read it, then prove it (audit workbooks) and govern it (operations). */
function Journey({ runs }: { runs: { status: string }[] }) {
  const { workspace, runFile } = useStudio();
  const changes = draftChanges(useDraft());
  const done = runs.filter((r) => r.status === "completed").length;
  const live = runs.filter((r) => r.status === "running" || r.status === "queued").length;
  const picked = !!workspace && !!runFile;
  // One step is "now": the first that is not done.
  const finished = [picked, picked && (changes > 0 || done > 0), done > 0 && !live, false];
  const now = finished.indexOf(false);
  const state = (i: number): StepState => (finished[i] ? "done" : i === now ? "now" : "next");
  const steps: { n: number; title: string; icon: typeof FolderOpen; screen: "workspace" | "setup" | "results" | "audit"; detail: string }[] = [
    { n: 1, title: "Pick a book", icon: FolderOpen, screen: "workspace", detail: picked ? `${runFile}` : "Link a folder or generate a demo book" },
    { n: 2, title: "Shape the run", icon: SlidersHorizontal, screen: "setup", detail: changes ? `${changes} change${changes === 1 ? "" : "s"} to the base run file` : "Dates, cases, tables, parameters" },
    { n: 3, title: "Run and read", icon: BarChart3, screen: "results", detail: live ? `${live} running now` : done ? `${done} completed run${done === 1 ? "" : "s"}` : "Headlines, cases, IFRS 17, every table" },
    { n: 4, title: "Prove and govern", icon: FileSpreadsheet, screen: "audit", detail: "Formula workbooks, governed jobs, approvals" },
  ];
  return (
    <ol className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Where you are">
      {steps.map((step) => (
        <li key={step.n}>
          <button
            onClick={() => navigate(step.screen)}
            className={cn(
              "flex h-full w-full items-start gap-3 rounded-xl border bg-surface p-3.5 text-left shadow-[var(--shadow-1)] transition hover:-translate-y-0.5 hover:shadow-[var(--shadow-2)]",
              state(step.n - 1) === "now" ? "border-signal/60 ring-1 ring-signal/25" : "border-border",
            )}
          >
            <span
              className={cn(
                "grid size-9 shrink-0 place-items-center rounded-full font-[family-name:var(--font-display)] text-[15px] font-semibold",
                state(step.n - 1) === "done" && "bg-pos-soft text-pos",
                state(step.n - 1) === "now" && "bg-signal text-white",
                state(step.n - 1) === "next" && "bg-surface-2 text-text-3",
              )}
            >
              {state(step.n - 1) === "done" ? <Check size={16} /> : step.n}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-1.5 font-semibold">
                <step.icon size={14} className="text-accent" /> {step.title}
              </span>
              <span className="type-caption block truncate font-normal text-text-2">{step.detail}</span>
            </span>
            {step.n === 4 && <ShieldCheck size={14} className="shrink-0 text-text-3" />}
          </button>
        </li>
      ))}
    </ol>
  );
}

function LinkDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [folder, setFolder] = useState("");
  const [name, setName] = useState("");
  const client = useQueryClient();
  const { setWorkspace } = useStudio();
  const link = useMutation({
    mutationFn: () => post<Workspace>("/api/workspaces", { folder, name }),
    onSuccess: (item) => {
      client.invalidateQueries({ queryKey: ["workspaces"] });
      setWorkspace(item.id);
      onClose();
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title="Link a folder"
      description="A folder on this computer that holds run files (JSON or YAML) and the inputs they name. Nothing in it is changed."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!folder} busy={link.isPending} onClick={() => link.mutate()}>
            Link
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="Folder">
          <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="C:\\valuations\\2025-Q4" autoFocus />
        </Field>
        <Field label="Name" hint="Defaults to the folder name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        {link.error && <Notice tone="error">{(link.error as Error).message}</Notice>}
      </div>
    </Dialog>
  );
}

function DemoDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const health = useHealth();
  const catalog = useCatalog();
  const [product, setProduct] = useState("TERM");
  const [count, setCount] = useState<number | null>(200);
  const [seed, setSeed] = useState<number | null>(209);
  const [features, setFeatures] = useState(false);
  const [name, setName] = useState("");
  const [job, setJob] = useState<string | null>(null);
  const client = useQueryClient();
  const { setWorkspace } = useStudio();
  const progress = useJob(job);
  const start = useMutation({
    mutationFn: () => post<Job>("/api/workspaces/demo", { product, count: count ?? 200, seed: seed ?? 209, features: product === "UNIT_LINKED" && features, name }),
    onSuccess: (data) => setJob(data.id),
  });
  useEffect(() => {
    if (progress.data?.status === "completed") {
      client.invalidateQueries({ queryKey: ["workspaces"] }).then(async () => {
        const data = await client.fetchQuery({ queryKey: ["workspaces"], queryFn: () => request<{ workspaces: Workspace[] }>("/api/workspaces") });
        const folder = (progress.data?.result as { folder?: string } | undefined)?.folder;
        const made = data.workspaces.find((w) => w.folder === folder);
        if (made) setWorkspace(made.id);
        setJob(null);
        onClose();
      });
    }
  }, [progress.data?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  const info = catalog.data?.[product];
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && !job && onClose()}
      title="New demo book"
      description="An invented book with a complete basis and every run file (valuation, cases, capital, IFRS 17 measurement and roll-forward where the product supports them). The data is invented for demonstration and is not a market calibration."
      footer={
        <>
          <Button onClick={onClose} disabled={!!job}>
            Cancel
          </Button>
          <Button variant="primary" busy={start.isPending || !!job} onClick={() => start.mutate()}>
            Generate
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="Product" className="col-span-2">
          <Select value={product} onChange={setProduct} options={(health.data?.demo_products ?? ["TERM"]).map((p): [string, string] => [p, titleCase(p)])} />
        </Field>
        {info && (
          <div className="type-small col-span-2 text-text-2">
            {info.family === "rider" ? "Rider" : info.family === "savings" ? "Savings product" : "Protection product"} · {info.measurement_model} · bases {info.bases.join(", ")} · {info.parameters.length} parameters · {info.tables.length} tables
          </div>
        )}
        <Field label="Policies">
          <NumberInput value={count} onChange={setCount} min={1} step={1} />
        </Field>
        <Field label="Seed">
          <NumberInput value={seed} onChange={setSeed} step={1} />
        </Field>
        <Field label="Name" className="col-span-2" hint="Defaults to the product name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        {product === "UNIT_LINKED" && (
          <div className="col-span-2">
            <Toggle checked={features} onChange={setFeatures} label="Funding, settlement and pension variants" />
          </div>
        )}
        {job && <div className="col-span-2">{progress.data?.status === "failed" ? <Notice tone="error">{progress.data.message}</Notice> : <Spinner label="Generating the book…" />}</div>}
        {start.error && (
          <Notice tone="error" className="col-span-2">
            {(start.error as Error).message}
          </Notice>
        )}
      </div>
    </Dialog>
  );
}
