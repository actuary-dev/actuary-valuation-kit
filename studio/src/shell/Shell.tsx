import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Moon, Play, RotateCcw, ShieldCheck, Sun, XCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { startCheck, startRun, useDescription, useHealth, useJob, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import { Button, Chip, Dialog, Notice, Select, Spinner } from "@/components/ui";
import { cn, fmtSeconds } from "@/lib/format";
import { draftChanges, toSetup, useDraft, useStudio } from "@/store/studio";
import { navigate, SCREENS, useScreen } from "./router";

export function Sidebar() {
  const screen = useScreen();
  const health = useHealth();
  const runs = useRuns();
  const running = runs.data?.runs.filter((r) => r.status === "running" || r.status === "queued").length ?? 0;
  return (
    <aside className="flex w-[var(--sidebar-width)] shrink-0 flex-col border-r border-border bg-surface">
      <div className="flex h-[var(--topbar-height)] flex-col justify-center border-b border-border px-5">
        <div className="flex items-center gap-2">
          <div className="grid size-7 place-items-center rounded-lg bg-accent text-on-accent">
            <svg viewBox="0 0 32 32" className="size-5">
              <path d="M6 22l5-12 4 8 3-5 6 11" stroke="currentColor" strokeWidth="2.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="text-[15px] leading-5 font-semibold tracking-tight">Valuation Studio</div>
            <div className="type-caption font-normal text-text-2">Actuary Valuation Kit {health.data?.version ?? ""}</div>
          </div>
        </div>
      </div>
      <nav className="flex flex-col gap-0.5 p-3" aria-label="Screens">
        {SCREENS.map((s) => (
          <a
            key={s.id}
            href={s.path}
            title={s.hint}
            aria-current={screen === s.id ? "page" : undefined}
            onClick={(event) => {
              if (event.metaKey || event.ctrlKey || event.button !== 0) return;
              event.preventDefault();
              navigate(s.id);
            }}
            className="flex h-9 items-center gap-3 rounded-md px-3 font-medium text-text no-underline hover:bg-surface-2 aria-[current=page]:bg-accent-soft aria-[current=page]:text-accent-text"
          >
            <s.icon size={17} />
            <span className="flex-1">{s.label}</span>
            {s.id === "results" && running > 0 && <Chip status="running">{running}</Chip>}
          </a>
        ))}
      </nav>
      <div className="type-caption mt-auto border-t border-border px-5 py-3 font-normal text-text-3">
        Runs and workbooks are kept in
        <div className="truncate font-mono text-[11px]" title={health.data?.home}>
          {health.data?.home}
        </div>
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
    if (workspace && files.data && !runFile && files.data.run_files.length) {
      const preferred = files.data.run_files.find((f) => f.file === "valuation.json") ?? files.data.run_files[0];
      setRunFile(preferred.file);
    }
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

  const ready = !!workspace && !!runFile && !description.isError;
  return (
    <header className="flex h-[var(--topbar-height)] shrink-0 items-center gap-3 border-b border-border bg-surface px-5">
      <div className="flex min-w-0 items-center gap-2">
        <Select
          className="w-52"
          value={workspace ?? ""}
          onChange={(value) => setWorkspace(value || null)}
          options={[["", "Choose a workspace…"], ...(workspaces.data?.workspaces ?? []).map((w): [string, string] => [w.id, w.name])]}
        />
        <Select
          className="w-56"
          value={runFile ?? ""}
          disabled={!workspace}
          onChange={(value) => setRunFile(value || null)}
          options={[["", "Run file…"], ...(files.data?.run_files ?? []).map((f): [string, string] => [f.file, `${f.file} · ${f.run_type}`])]}
        />
      </div>
      {changes > 0 && (
        <div className="flex items-center gap-1">
          <Chip status="edited">{changes} change{changes === 1 ? "" : "s"} to the base run file</Chip>
          <Button variant="ghost" size="sm" icon={<RotateCcw size={13} />} onClick={() => confirm("Discard every change to this run file?") && resetDraft()}>
            Discard
          </Button>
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
  if (workspace && runFile) return <>{children}</>;
  return (
    <div className={cn("mx-auto max-w-xl pt-16")}>
      <Notice tone="info">
        Choose a workspace and a run file first.{" "}
        <button className="font-semibold underline" onClick={() => navigate("workspace")}>
          Open Workspaces
        </button>
      </Notice>
    </div>
  );
}
