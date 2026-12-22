import { Check, FolderOpen, Moon, Play, RotateCcw, Sun } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { useDescription, useHealth, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import { usable, useRunScope } from "@/api/scopes";
import { confirmed } from "@/components/confirm";
import { Button, Chip, Empty, Select, Spinner, Unread } from "@/components/ui";
import { RunReview, ScopeState, useReview } from "@/features/RunReview";
import { cn, runTypeLabel } from "@/lib/format";
import { active } from "@/lib/status";
import { prepareSteps, type PrepareScreen, type Step } from "@/lib/steps";
import { useConnection } from "@/store/connection";
import { draftChanges, known, useDraft, useSaved, useStudio } from "@/store/studio";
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
  const running = runs.data?.runs.filter((r) => active(r.status)).length ?? 0;
  const { workspace, runFile } = useStudio();
  const scope = useRunScope(workspace, runFile);
  const saved = useSaved();
  const connection = useConnection((s) => s.state);
  const steps = prepareSteps(!!workspace && !!runFile, useDraft(), usable(scope.data?.scope) && saved?.state === "saved");
  return (
    <aside className="flex w-16 shrink-0 flex-col bg-rail text-rail-text lg:w-[var(--sidebar-width)]">
      <div className="flex h-[var(--topbar-height)] items-center justify-center gap-2.5 px-3 lg:justify-start lg:px-5">
        <Mark className="size-8 shrink-0" />
        <div className="hidden lg:block">
          <div className="font-[family-name:var(--font-display)] text-[17px] leading-5 font-semibold tracking-tight text-white">Valuation Studio</div>
          <div className="type-caption font-normal text-rail-muted">{health.data ? `AVK ${health.data.version}` : connection === "offline" ? "Not connected" : "Connecting…"}</div>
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
                  title={`${s.label}. ${s.hint}${s.step ? stepText(steps[s.id as PrepareScreen]) : ""}`}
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
                    <StepMark number={s.step} step={steps[s.id as PrepareScreen]} current={current} />
                  )}
                  {s.id === "results" && running > 0 && (
                    <span title={`${running} under way`} className="absolute top-1.5 right-1.5 grid min-w-4 place-items-center rounded-full bg-signal px-1 text-[10px] font-bold text-[#0f1f1e] lg:static lg:h-5 lg:min-w-5">{running}</span>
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
          {health.data?.home ?? "…"}
        </div>
        <EndSession />
      </div>
    </aside>
  );
}

const stepText = (step: Step) => (step.state === "done" ? " Complete." : step.state === "edited" ? ` ${step.changes} change${step.changes === 1 ? "" : "s"}, not checked yet.` : "");

/** The step's number, the number of changes made on it, or a tick once it is complete. */
function StepMark({ number, step, current }: { number: number; step: Step; current: boolean }) {
  return (
    <span
      className={cn(
        "hidden h-5 min-w-5 place-items-center rounded-full border px-1 text-[10px] font-semibold lg:grid",
        step.state === "done" && "border-transparent bg-accent-2 text-white dark:text-[#04201d]",
        step.state === "edited" && "border-transparent bg-signal text-[#0f1f1e]",
        step.state === "open" && (current ? "border-signal text-signal" : "border-rail-muted/40 text-rail-muted"),
      )}
    >
      {step.state === "done" ? <Check size={11} strokeWidth={3} aria-hidden="true" /> : step.state === "edited" ? step.changes : number}
      <span className="sr-only">{stepText(step)}</span>
    </span>
  );
}

export function TopBar() {
  const { workspace, runFile, setWorkspace, setRunFile, theme, setTheme, resetDraft } = useStudio();
  const workspaces = useWorkspaces();
  const files = useRunFiles(workspace);
  const draft = useDraft();
  const description = useDescription(workspace, runFile);
  const changes = draftChanges(draft);
  const scope = useRunScope(workspace, runFile);
  const review = useReview((s) => s.show);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const usable = files.data?.run_files.filter((f) => !f.problem) ?? [];
    if (workspace && !runFile && usable.length) setRunFile((usable.find((f) => f.file === "valuation.json") ?? usable[0]).file);
  }, [workspace, files.data, runFile, setRunFile]);

  // A workspace that was unlinked, here or in another tab, is no longer worked on. A list on
  // its way may already hold a workspace that was linked a moment ago, so it is waited for.
  const gone = !!workspace && workspaces.isSuccess && !workspaces.isFetching && !workspaces.data.workspaces.some((w) => w.id === workspace);
  useEffect(() => {
    if (gone) setWorkspace(null);
  }, [gone, setWorkspace]);

  const online = useConnection((s) => s.state === "online");
  const loaded = useSaved();
  const ready = online && !!workspace && !!runFile && !description.isError && known(loaded) && loaded?.state !== "conflict";
  const listed = (files.data?.run_files ?? []).filter((f) => !f.problem || f.file === runFile).map((f): [string, string] => [f.file, f.run_type ? `${f.file} · ${runTypeLabel(f.run_type)}` : f.file]);
  if (runFile && !listed.some(([file]) => file === runFile)) listed.push([runFile, files.isSuccess ? `${runFile} · not in this folder` : runFile]);
  const discard = async () => {
    const yes = await confirmed({ title: `Discard ${changes === 1 ? "this change" : `these ${changes} changes`}?`, body: `${runFile} is then set up as it is in its folder. This cannot be undone.`, action: "Discard", danger: true });
    if (yes) resetDraft();
  };
  return (
    <header className="flex min-h-[var(--topbar-height)] shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-surface/90 px-4 py-2.5 backdrop-blur lg:px-6">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <span className="type-overline hidden text-text-3 xl:inline">Working on</span>
        <Select
          className="w-52 xl:w-60"
          label="Workspace"
          value={workspace ?? ""}
          onChange={(value) => setWorkspace(value || null)}
          options={[["", workspaces.isPending ? "Loading…" : "Choose a workspace"], ...(workspaces.data?.workspaces ?? []).map((w): [string, string] => [w.id, w.name])]}
        />
        <span className="text-text-3" aria-hidden="true">/</span>
        <Select
          className="w-56 xl:w-64"
          value={runFile ?? ""}
          disabled={!workspace}
          onChange={(value) => setRunFile(value || null)}
          label="Run file"
          options={[["", "Choose a run file"], ...listed]}
        />
      </div>
      {(changes > 0 || (loaded && loaded.state !== "saved")) && (
        <div className="flex items-center gap-1.5">
          {changes > 0 && (
            <>
              <Chip tone="edit" title={`Against ${runFile} as it is in its folder`}>{changes} change{changes === 1 ? "" : "s"}</Chip>
              <Button variant="ghost" size="sm" icon={<RotateCcw size={13} />} onClick={() => void discard()}>
                Discard
              </Button>
            </>
          )}
          <SaveState />
        </div>
      )}
      <div className="ml-auto flex items-center gap-2">
        {workspace && runFile && scope.data && <ScopeState scope={scope.data.scope} />}
        <Button variant="primary" icon={<Play size={15} />} disabled={!ready} onClick={review} title="Check the run and its inputs without projecting, then approve and start it">
          Check and run
        </Button>
        <button className="rounded-md p-2 text-text-2 hover:bg-surface-2" onClick={() => setTheme(theme === "light" ? "dark" : "light")} aria-label={`Use the ${theme === "light" ? "dark" : "light"} theme`} title={`Use the ${theme === "light" ? "dark" : "light"} theme`}>
          {theme === "light" ? <Moon size={17} /> : <Sun size={17} />}
        </button>
      </div>
      <RunReview />
    </header>
  );
}

export function NeedRunFile({ children }: { children: ReactNode }) {
  const { workspace, runFile } = useStudio();
  const saved = useSaved();
  const described = useDescription(workspace, runFile);
  // An edit made before the stored changes arrive would replace them.
  if (workspace && runFile) {
    if (!known(saved)) return saved?.state === "unread" ? null : <Spinner label="Loading your changes" />;
    if (described.data) return <>{children}</>;
    return described.error ? <Unread what={runFile} error={described.error} retry={described.refetch} busy={described.isFetching} /> : <Spinner label={`Reading ${runFile}`} />;
  }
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
          The screens under Prepare change one run file of one workspace. Choose both in the bar above. To link a folder or generate a demo book, open Workspaces.
        </Empty>
      </div>
    </div>
  );
}
