import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Check, FileJson, FileSpreadsheet, FolderOpen, FolderPlus, Link2Off, Play, SlidersHorizontal, Sparkles } from "lucide-react";
import { useState } from "react";
import { request, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import type { Workspace } from "@/api/types";
import { confirmed } from "@/components/confirm";
import { Button, Card, Chip, Empty, Notice, PageHeader, Spinner, StatusChip, Unread } from "@/components/ui";
import { DemoDialog, LinkDialog } from "@/features/BookDialogs";
import { cn, fmtSeconds, fmtTime, runTypeLabel } from "@/lib/format";
import { productLabel } from "@/lib/labels";
import { active } from "@/lib/status";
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
  Valuation: "Reserves, best estimate liability, profits and capital by projection step; cases add sensitivities",
  Sensitivities: "Named cases with shocks and input overrides around the base",
  StressCapital: "Stress losses combined with correlations into capital and cost of capital",
  IFRS17: "Measurement by group under the general model or the variable fee approach; optional roll-forward",
  TechnicalProvisions: "Best estimate and risk margin from the stress losses",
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
  const askUnlink = async (item: Workspace) => {
    if (await confirmed({ title: `Unlink ${item.name}?`, body: "It leaves this list. Its folder and its runs stay on disk, and you can link the folder again.", action: "Unlink" })) unlink.mutate(item.id);
  };
  const list = workspaces.data?.workspaces ?? [];
  const recent = (runs.data?.runs ?? []).filter((r) => !workspace || r.workspace === workspace).slice(0, 12);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Books"
        subtitle="A book is a folder of policies, assumption tables and run files. The studio never changes it: every run works on its own copy."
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
      <Journey runs={(runs.data?.runs ?? []).filter((r) => !workspace || r.workspace === workspace)} />
      {workspaces.isPending && <Spinner label="Loading your books" />}
      {workspaces.error && !workspaces.data && <Unread what="The list of books" error={workspaces.error} retry={workspaces.refetch} busy={workspaces.isFetching} />}
      {unlink.error && <Notice tone="error">{(unlink.error as Error).message}</Notice>}
      {!list.length && workspaces.isSuccess && (
        <Card>
          <Empty icon={<FolderOpen size={30} />} title="No book yet" action={<Button variant="primary" icon={<Sparkles size={15} />} onClick={() => setDemo(true)}>Make a demo book</Button>}>
            Start with an invented book for any product: term, riders, credit life, unit-linked or participating. Or link a folder that already holds a run file.
          </Empty>
        </Card>
      )}
      {(list.length > 0 || recent.length > 0) && <div className="grid grid-cols-1 gap-5 @5xl/main:grid-cols-[minmax(0,340px)_minmax(0,1fr)]">
        <div className="grid content-start gap-2 md:grid-cols-2 @5xl/main:grid-cols-1">
          {list.map((item) => (
            <WorkspaceCard key={item.id} item={item} active={item.id === workspace} onSelect={() => item.id !== workspace && setWorkspace(item.id)} onUnlink={() => void askUnlink(item)} />
          ))}
        </div>
        <div className="flex min-w-0 flex-col gap-5">
          {workspace && (
            <Card title="Run files" subtitle="Choose the run to start from. Every setting, table and parameter can then be changed before running.">
              {files.isPending ? (
                <Spinner label="Reading the run files" />
              ) : files.error ? (
                <Unread what="The run files" error={files.error} retry={files.refetch} busy={files.isFetching} />
              ) : files.data?.run_files.length ? (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 @7xl/main:grid-cols-3">
                  {files.data.run_files.map((f) => f.problem ? (
                    <div key={f.file} className="flex flex-col gap-1.5 rounded-lg border border-l-4 border-border border-l-neg p-3">
                      <div className="flex items-center gap-2">
                        <FileJson size={16} className="text-neg" aria-hidden="true" />
                        <span className="font-semibold">{f.file}</span>
                      </div>
                      <div><StatusChip status="unusable" /></div>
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
                      aria-current={runFile === f.file || undefined}
                      className={cn("flex flex-col gap-1.5 rounded-lg border border-l-4 border-border p-3 text-left transition hover:bg-accent-soft/40 hover:shadow-[var(--shadow-2)]", runFile === f.file && "bg-accent-soft/60 ring-1 ring-accent")}
                    >
                      <div className="flex items-center gap-2">
                        <FileJson size={16} className="shrink-0 text-accent" aria-hidden="true" />
                        <span className="min-w-0 flex-1 truncate font-semibold" title={f.file}>{f.file}</span>
                        {runFile === f.file && <Check size={15} className="shrink-0 text-accent" aria-label="Chosen" />}
                      </div>
                      <div className="flex flex-wrap gap-1">
                        <Chip>{runTypeLabel(f.run_type ?? "")}</Chip>
                        {f.cases && <Chip>With cases</Chip>}
                        {f.roll_forward && <Chip>Roll-forward</Chip>}
                        {f.version === 2 && <Chip>Format 2</Chip>}
                      </div>
                      <div className="type-caption font-normal text-text-2">
                        {f.products.map(productLabel).join(", ")} · valued {f.valuation_date}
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
          <Card title="Recent runs" subtitle={workspace ? "Of the book you are working on" : "Of every book"} padded={false}>
            {runs.isPending ? (
              <Spinner label="Loading the runs" />
            ) : recent.length ? (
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
                      <td className="font-medium">
                        <button className="max-w-72 truncate text-left hover:underline" title={r.label}>{r.label}</button>
                      </td>
                      <td>{runTypeLabel(r.run_type)}</td>
                      <td>{r.products.map(productLabel).join(", ")}</td>
                      <td>{r.valuation_date}</td>
                      <td>
                        <StatusChip status={r.status} />
                      </td>
                      <td>{fmtTime(r.created)}</td>
                      <td className="num">{fmtSeconds(r.seconds)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <Empty icon={<Play size={26} />} title="No runs yet">
                Choose a run file above, change what you need, then press Check and run.
              </Empty>
            )}
          </Card>
        </div>
      </div>}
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
                <Check size={11} aria-hidden="true" /> Working on
              </span>
            )}
          </div>
          <div className="type-caption truncate font-normal text-text-3" title={item.folder}>
            Folder {item.folder.split(/[\\/]/).slice(-1)[0]}
          </div>
          <div className="mt-1.5 flex gap-1">{demo ? <Chip>Demo · {productLabel(demo)}</Chip> : <Chip>Linked folder</Chip>}</div>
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
  const live = runs.filter((r) => active(r.status)).length;
  const picked = !!workspace && !!runFile;
  // One step is "now": the first that is not done.
  const finished = [picked, picked && (changes > 0 || done > 0), done > 0 && !live, false];
  const now = finished.indexOf(false);
  const state = (i: number): StepState => (finished[i] ? "done" : i === now ? "now" : "next");
  const steps: { n: number; title: string; icon: typeof FolderOpen; screen: "workspace" | "setup" | "results" | "audit"; detail: string }[] = [
    { n: 1, title: "Pick a book", icon: FolderOpen, screen: "workspace", detail: picked ? `${runFile}` : "Link a folder or generate a demo book" },
    { n: 2, title: "Shape the run", icon: SlidersHorizontal, screen: "setup", detail: changes ? `${changes} change${changes === 1 ? "" : "s"} to ${runFile}` : "Dates, cases, tables, parameters" },
    { n: 3, title: "Run and read", icon: BarChart3, screen: "results", detail: live ? `${live} under way` : done ? `${done} completed run${done === 1 ? "" : "s"}` : "Headlines, cases, IFRS 17, every table" },
    { n: 4, title: "Prove and govern", icon: FileSpreadsheet, screen: "audit", detail: "Formula workbooks, governed jobs, approvals" },
  ];
  return (
    <ol className="grid grid-cols-1 gap-3 sm:grid-cols-2 @5xl/main:grid-cols-4" aria-label="Where you are">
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
                state(step.n - 1) === "now" && "bg-signal text-[#0f1f1e]",
                state(step.n - 1) === "next" && "bg-surface-2 text-text-3",
              )}
            >
              {state(step.n - 1) === "done" ? <Check size={16} /> : step.n}
            </span>
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-1.5 font-semibold">
                <step.icon size={14} className="text-accent" /> {step.title}
              </span>
              <span className="type-caption block font-normal text-text-2">{step.detail}</span>
              <span className="sr-only">{{ done: "Done", now: "Next", next: "" }[state(step.n - 1)]}</span>
            </span>
          </button>
        </li>
      ))}
    </ol>
  );
}
