import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FolderOpen, Moon, Play, RotateCcw, ShieldCheck, Sun, XCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { startCheck, startRun, useDescription, useHealth, useJob, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import { Button, Chip, Dialog, Empty, Notice, Select, Spinner } from "@/components/ui";
import { cn, fmtSeconds } from "@/lib/format";
import { useConnection } from "@/store/connection";
import { draftChanges, toSetup, useDraft, useSaved, useStudio } from "@/store/studio";
import { GROUPS, navigate, SCREENS, useScreen } from "./router";
import { EndSession, SaveState } from "./SessionBar";

/** The studio's mark: a run-off curve stepping down through projection months, with the
 * valuation date as a saffron point. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="url(#mark-fill)" />
      <defs>
        <linearGradient id="mark-fill" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#14897e" />
          <stop offset="1" stopColor="#0b4f49" />
        </linearGradient>
      </defs>
      <path d="M7 9.5h4v3.5h4v3.5h4v3h4v2.5h2.5" stroke="#d7efe9" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="7" cy="9.5" r="2.6" fill="#f0a73c" />
    </svg>
  );
}

export function Sidebar() {
  const screen = useScreen();
  const health = useHealth();
  const runs = useRuns();
  const running = runs.data?.runs.filter((r) => r.status === "running" || r.status === "queued").length ?? 0;
  return (
    <aside className="flex w-16 shrink-0 flex-col bg-rail text-rail-text lg:w-[var(--sidebar-width)]">
      <div className="flex h-[var(--topbar-height)] items-center justify-center gap-2.5 px-3 lg:justify-start lg:px-5">
        <Mark className="size-8 shrink-0" />
        <div className="hidden lg:block">
          <div className="font-[family-name:var(--font-display)] text-[17px] leading-5 font-semibold tracking-tight text-white">Valuation Studio</div>
          <div className="type-caption font-normal text-rail-muted">AVK {health.data?.version ?? ""}</div>
        </div>
      </div>
      <nav className="scroll-thin flex flex-1 flex-col gap-4 overflow-y-auto px-2 py-3 lg:px-3" aria-label="Screens">
        {GROUPS.map((group) => (
          <div key={group} className="flex flex-col gap-0.5">
            <div className="type-overline hidden px-3 pb-1 text-rail-muted lg:block">{group}</div>
            <div className="mx-auto mb-1 h-px w-6 bg-rail-2 lg:hidden" />
            {SCREENS.filter((s) => s.group === group).map((s) => {
              const current = screen === s.id;
              return (
                <a
                  key={s.id}
                  href={s.path}
                  title={`${s.label}: ${s.hint}`}
                  aria-current={current ? "page" : undefined}
                  onClick={(event) => {
                    if (event.metaKey || event.ctrlKey || event.button !== 0) return;
                    event.preventDefault();
                    navigate(s.id);
                  }}
                  className={cn(
                    "group relative flex h-10 items-center justify-center gap-3 rounded-lg px-3 font-medium text-rail-text/85 no-underline transition-colors hover:bg-rail-2 hover:text-white lg:justify-start",
                    current && "bg-rail-2 text-white",
                  )}
                >
                  {current && <span className="absolute top-2 bottom-2 left-0 w-[3px] rounded-full bg-signal" />}
                  <s.icon size={18} className={cn("shrink-0", current ? "text-signal" : "text-rail-muted group-hover:text-rail-text")} />
                  <span className="hidden flex-1 truncate lg:inline">{s.label}</span>
                  {s.step > 0 && (
                    <span className={cn("hidden size-5 place-items-center rounded-full border text-[10px] font-semibold lg:grid", current ? "border-signal text-signal" : "border-rail-muted/40 text-rail-muted")}>{s.step}</span>
                  )}
                  {s.id === "results" && running > 0 && (
                    <span className="absolute top-1.5 right-1.5 grid min-w-4 place-items-center rounded-full bg-signal px-1 text-[10px] font-bold text-rail lg:static lg:h-5 lg:min-w-5">{running}</span>
                  )}
                </a>
              );
            })}
          </div>
        ))}
      </nav>
      <div className="type-caption hidden border-t border-rail-2 px-5 py-3 font-normal text-rail-muted lg:block">
        Runs and workbooks are kept in
        <div className="truncate font-mono text-[11px] text-rail-text/80" title={health.data?.home}>
          {health.data?.home}
        </div>
        <EndSession />
      </div>
    </aside>
  );
}

export function TopBar() {
  const { workspace, runFile, setWorkspace, setRunFile, theme, setTheme, resetDraft, setOpenRun } = useStudio();
  const workspaces = useWorkspaces();
  const files = useRunFiles(workspace);
  const draft = useDraft();
  const description = useDescription(workspace, runFile);
  const changes = draftChanges(draft);
  const [checkJob, setCheckJob] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const client = useQueryClient();

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const usable = files.data?.run_files.filter((f) => !f.problem) ?? [];
    if (workspace && !runFile && usable.length) setRunFile((usable.find((f) => f.file === "valuation.json") ?? usable[0]).file);
  }, [workspace, files.data, runFile, setRunFile]);

  const run = useMutation({
    mutationFn: () => startRun(toSetup(workspace!, runFile!, draft)),
    onSuccess: (data) => {
      setError(null);
      setOpenRun(data.run.id);
      client.invalidateQueries({ queryKey: ["runs"] });
      navigate("results");
    },
    onError: (e: Error) => setError(e.message),
  });
  const check = useMutation({
    mutationFn: () => startCheck(toSetup(workspace!, runFile!, draft)),
    onSuccess: (job) => {
      setError(null);
      setCheckJob(job.id);
    },
    onError: (e: Error) => setError(e.message),
  });

  const online = useConnection((s) => s.state === "online");
  const loaded = useSaved();
  const ready = online && !!workspace && !!runFile && !description.isError && !!loaded && loaded.state !== "loading" && loaded.state !== "conflict";
  return (
    <header className="flex min-h-[var(--topbar-height)] shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-surface/90 px-4 py-2.5 backdrop-blur lg:px-6">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <span className="type-overline hidden text-text-3 xl:inline">Working on</span>
        <Select
          className="w-44 xl:w-52"
          label="Workspace"
          value={workspace ?? ""}
          onChange={(value) => setWorkspace(value || null)}
          options={[["", "Choose a workspace…"], ...(workspaces.data?.workspaces ?? []).map((w): [string, string] => [w.id, w.name])]}
        />
        <span className="text-text-3">/</span>
        <Select
          className="w-48 xl:w-56"
          value={runFile ?? ""}
          disabled={!workspace}
          onChange={(value) => setRunFile(value || null)}
          label="Run file"
          options={[["", "Run file…"], ...(files.data?.run_files ?? []).filter((f) => !f.problem || f.file === runFile).map((f): [string, string] => [f.file, `${f.file} · ${f.run_type}`])]}
        />
      </div>
      {changes > 0 && (
        <div className="flex items-center gap-1">
          <Chip status="edited">{changes} change{changes === 1 ? "" : "s"} to the base run file</Chip>
          <Button variant="ghost" size="sm" icon={<RotateCcw size={13} />} onClick={() => confirm("Discard every change to this run file?") && resetDraft()}>
            Discard
          </Button>
          <SaveState />
        </div>
      )}
      <div className="ml-auto flex items-center gap-2">
        {error && (
          <span className="type-small max-w-md truncate text-neg" title={error}>
            {error}
          </span>
        )}
        <Button icon={<ShieldCheck size={15} />} disabled={!ready} busy={check.isPending} onClick={() => check.mutate()} title="Validate the composed run file and every input, without projecting">
          Validate
        </Button>
        <Button variant="primary" icon={<Play size={15} />} disabled={!ready} busy={run.isPending} onClick={() => run.mutate()}>
          Run
        </Button>
        <button className="rounded-md p-2 text-text-2 hover:bg-surface-2" onClick={() => setTheme(theme === "light" ? "dark" : "light")} aria-label="Switch theme">
          {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
        </button>
      </div>
      <CheckDialog job={checkJob} onClose={() => setCheckJob(null)} />
    </header>
  );
}

function CheckDialog({ job, onClose }: { job: string | null; onClose: () => void }) {
  const query = useJob(job);
  const data = query.data;
  const result = data?.result as { ok: boolean; summaries?: string[]; cases?: string[]; message?: string; error?: string } | undefined;
  return (
    <Dialog open={!!job} onOpenChange={(open) => !open && onClose()} title="Input check" description="The composed run file through AVK's own validation gate: configuration, every table and every policy.">
      {!data || data.status === "queued" || data.status === "running" ? (
        <Spinner label={`Checking… ${data?.stage ?? ""} ${fmtSeconds(data?.seconds ?? 0)}`} />
      ) : result?.ok ? (
        <div className="flex flex-col gap-3">
          <Notice tone="ok">
            <span className="inline-flex items-center gap-2">
              <CheckCircle2 size={16} /> Every input passed. The run can project.
            </span>
          </Notice>
          <ul className="type-small list-disc pl-5 text-text-2">
            {result.summaries?.map((s) => <li key={s}>{s}</li>)}
            {!!result.cases?.length && <li>Cases: {result.cases.join(", ")}</li>}
          </ul>
        </div>
      ) : (
        <Notice tone="error">
          <div className="flex items-start gap-2">
            <XCircle size={16} className="mt-0.5 shrink-0" />
            <div className="font-mono text-[12px] whitespace-pre-wrap">
              {result?.error}: {result?.message ?? data.message}
            </div>
          </div>
        </Notice>
      )}
    </Dialog>
  );
}

export function NeedRunFile({ children }: { children: ReactNode }) {
  const { workspace, runFile } = useStudio();
  const saved = useSaved();
  // An edit made before the stored changes arrive would replace them.
  if (workspace && runFile) return saved && saved.state !== "loading" ? <>{children}</> : <Spinner label="Loading your changes" />;
  return (
    <div className="mx-auto max-w-xl pt-10">
      <div className="rounded-2xl border border-border bg-surface shadow-[var(--shadow-1)]">
        <Empty
          title={workspace ? "Choose a run file" : "Pick the book to work on"}
          action={
            <Button variant="primary" icon={<FolderOpen size={15} />} onClick={() => navigate("workspace")}>
              Open Workspaces
            </Button>
          }
        >
          Every screen in Prepare edits one run file of one workspace. Choose them in the bar above, or link a folder or generate a demo book on Workspaces.
        </Empty>
      </div>
    </div>
  );
}
