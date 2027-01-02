import * as RadixDialog from "@radix-ui/react-dialog";
import { Check, ChevronsDownUp, ChevronsUpDown, FolderOpen, Menu, MessageSquareText, Moon, Play, RotateCcw, Sun } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { create } from "zustand";
import { useAssistantStatus } from "@/api/assistant";
import { useDescription, useHealth, useRunFiles, useRuns, useWorkspaces } from "@/api/client";
import { usable, useRunScope } from "@/api/scopes";
import { confirmed } from "@/components/confirm";
import { Button, Chip, Empty, PageHeader, Select, Spinner, Unread } from "@/components/ui";
import { RunReview, ScopeState, useReview } from "@/features/RunReview";
import { useMedia } from "@/hooks/useMedia";
import { cn, keys, runTypeLabel } from "@/lib/format";
import { active } from "@/lib/status";
import { prepareSteps, type PrepareScreen, type Step } from "@/lib/steps";
import { useAssistant } from "@/store/assistant";
import { useConnection } from "@/store/connection";
import { draftChanges, known, useDraft, useSaved, useStudio } from "@/store/studio";
import { GROUPS, isAgentic, navigate, PLAIN, SCREENS, titleOf, useScreen } from "./router";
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

/** Every screen, by what it is for. On a narrow page only the marks show; on a phone the
 * whole list opens from the menu button. */
export function Sidebar({ narrow }: { narrow: boolean }) {
  const { menu, setMenu } = useMenu();
  const phone = !useMedia("(min-width: 768px)");
  if (!phone)
    return (
      <aside className={cn("flex shrink-0 flex-col bg-rail text-rail-text", narrow ? "w-16" : "w-[var(--sidebar-width)]")}>
        <Rail full={!narrow} />
      </aside>
    );
  return (
    <RadixDialog.Root open={menu} onOpenChange={setMenu}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="veil fixed inset-0 z-40" />
        <RadixDialog.Content asChild aria-describedby={undefined}>
          <aside className="slide-left fixed inset-y-0 left-0 z-50 flex w-[min(19rem,86vw)] flex-col bg-rail text-rail-text shadow-[var(--shadow-3)]">
            <RadixDialog.Title className="sr-only">Screens</RadixDialog.Title>
            <Rail full onGo={() => setMenu(false)} />
          </aside>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

/** Whether the list of screens is open on a phone. */
const useMenu = create<{ menu: boolean; setMenu: (menu: boolean) => void }>()((set) => ({ menu: false, setMenu: (menu) => set({ menu }) }));

function Rail({ full, onGo }: { full: boolean; onGo?: () => void }) {
  const screen = useScreen();
  const health = useHealth();
  const runs = useRuns();
  const agents = !!useAssistantStatus();
  const shown = SCREENS.filter((s) => agents || !isAgentic(s));
  const running = runs.data?.runs.filter((r) => active(r.status)).length ?? 0;
  const { workspace, runFile, every, setEvery } = useStudio();
  const scope = useRunScope(workspace, runFile);
  const saved = useSaved();
  const connection = useConnection((s) => s.state);
  const steps = prepareSteps(!!workspace && !!runFile, useDraft(), usable(scope.data?.scope) && saved?.state === "saved");
  return (
    <>
      <div className={cn("flex h-[var(--topbar-height)] shrink-0 items-center gap-2.5", full ? "px-5" : "justify-center")}>
        <Mark className="size-8 shrink-0" />
        {full && (
          <div>
            <div className="font-[family-name:var(--font-display)] text-[17px] leading-5 font-semibold tracking-tight text-white">Valuation Studio</div>
            <div className="type-caption font-normal text-rail-muted">{health.data ? `AVK ${health.data.version}` : connection === "offline" ? "Not connected" : "Connecting…"}</div>
          </div>
        )}
      </div>
      <nav className={cn("scroll-thin flex flex-1 flex-col overflow-y-auto py-2", full ? "gap-3 px-3" : "gap-2 px-2")} aria-label="Screens">
        {(every ? GROUPS.filter((group) => shown.some((s) => s.group === group)) : [null]).map((group) => (
          <div key={group} className="flex flex-col gap-0.5">
            {group && (full ? <div className="type-overline px-3 pb-1 text-rail-muted">{group}</div> : <div className="mx-auto mb-1 h-px w-6 bg-rail-2" />)}
            {shown.filter((s) => (every ? s.group === group : PLAIN.includes(s.id) || s.id === screen)).map((s) => {
              const current = screen === s.id;
              return (
                <a
                  key={s.id}
                  href={s.path}
                  title={`${s.label}. ${s.hint}.${s.step ? stepText(steps[s.id as PrepareScreen]) : ""}`}
                  aria-current={current ? "page" : undefined}
                  onClick={(event) => {
                    if (event.metaKey || event.ctrlKey || event.button !== 0) return;
                    event.preventDefault();
                    navigate(s.id);
                    onGo?.();
                  }}
                  className={cn(
                    "group relative flex h-9 items-center gap-3 rounded-lg px-3 font-medium text-rail-text/85 no-underline transition-colors hover:bg-rail-2 hover:text-white",
                    onGo && "h-11",
                    !full && "h-10 justify-center",
                    current && "bg-rail-2 text-white",
                  )}
                >
                  {current && <span className="absolute top-2 bottom-2 left-0 w-[3px] rounded-full bg-signal" />}
                  <s.icon size={18} className={cn("shrink-0", current ? "text-signal" : "text-rail-muted group-hover:text-rail-text")} aria-hidden="true" />
                  <span className={full ? "flex-1 truncate" : "sr-only"}>{s.label}</span>
                  {s.step > 0 && full && every && <StepMark number={s.step} step={steps[s.id as PrepareScreen]} current={current} />}
                  {s.id === "results" && running > 0 && (
                    <span title={`${running} under way`} className={cn("grid place-items-center rounded-full bg-signal px-1 text-[10px] font-bold text-[#0f1f1e]", full ? "h-5 min-w-5" : "absolute top-1.5 right-1.5 min-w-4")}>{running}</span>
                  )}
                </a>
              );
            })}
          </div>
        ))}
        <button aria-expanded={every} title={every ? "Show only the screens most people need" : "Show every screen, also those for experts"} onClick={() => setEvery(!every)} className={cn("flex h-9 items-center gap-3 rounded-lg px-3 font-medium text-rail-muted hover:bg-rail-2 hover:text-white", onGo && "h-11", !full && "h-10 justify-center")}>
          {every ? <ChevronsDownUp size={18} className="shrink-0" aria-hidden="true" /> : <ChevronsUpDown size={18} className="shrink-0" aria-hidden="true" />}
          <span className={full ? "" : "sr-only"}>{every ? "Fewer screens" : "All screens"}</span>
        </button>
      </nav>
      {full && (
        <div className="type-caption border-t border-rail-2 px-5 py-3 font-normal text-rail-muted" title={health.data?.home}>
          <p>Your books and runs are kept on this computer.</p>
          <EndSession />
        </div>
      )}
    </>
  );
}

const stepText = (step: Step) => (step.state === "done" ? " Complete." : step.state === "edited" ? ` ${step.changes} change${step.changes === 1 ? "" : "s"}, not checked yet.` : "");

/** The step's number, the number of changes made on it, or a tick once it is complete. */
function StepMark({ number, step, current }: { number: number; step: Step; current: boolean }) {
  return (
    <span
      className={cn(
        "grid h-5 min-w-5 place-items-center rounded-full border px-1 text-[10px] font-semibold",
        step.state === "done" && "border-transparent bg-accent-2 text-white dark:text-[#04201d]",
        step.state === "edited" && "border-transparent bg-signal text-[#0f1f1e]",
        step.state === "open" && (current ? "border-signal text-white" : "border-rail-muted/40 text-rail-muted"),
      )}
    >
      {step.state === "done" ? <Check size={11} strokeWidth={3} aria-hidden="true" /> : step.state === "edited" ? step.changes : number}
      <span className="sr-only">{stepText(step)}</span>
    </span>
  );
}

/** The screens where a run is put together: running it is their main action. */
const PREPARING = new Set<string>(["setup", "product", "assumptions", "policies"]);

export function TopBar() {
  const screen = useScreen();
  const { workspace, runFile, openRun, setWorkspace, setOpenRun, setRunFile, theme, setTheme, resetDraft, every } = useStudio();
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
  // The book of the open run, else of the latest one, else the first: nobody has to choose it.
  const runs = useRuns();
  const list = workspaces.data?.workspaces ?? [];
  const latest = [runs.data?.runs.find((r) => r.id === openRun), ...(runs.data?.runs ?? [])].find((r) => list.some((w) => w.id === r?.workspace))?.workspace ?? list[0]?.id;
  useEffect(() => {
    if (!workspace && latest && !runs.isPending) setWorkspace(latest);
  }, [workspace, latest, runs.isPending, setWorkspace]);

  // A run opened from anywhere brings its book with it.
  const followed = useRef(openRun);
  const opened = runs.data?.runs.find((r) => r.id === openRun)?.workspace;
  useEffect(() => {
    if (openRun === followed.current || (openRun && !opened)) return;
    followed.current = openRun;
    if (opened && opened !== workspace && list.some((w) => w.id === opened)) setWorkspace(opened);
  }, [openRun, opened, workspace, list, setWorkspace]);

  const online = useConnection((s) => s.state === "online");
  const loaded = useSaved();
  const ready = online && !!workspace && !!runFile && !description.isError && known(loaded) && loaded?.state !== "conflict";
  const listed = (files.data?.run_files ?? []).filter((f) => !f.problem || f.file === runFile).map((f): [string, string] => [f.file, f.run_type ? `${f.file} · ${runTypeLabel(f.run_type)}` : f.file]);
  if (runFile && !listed.some(([file]) => file === runFile)) listed.push([runFile, files.isSuccess ? `${runFile} · not in this folder` : runFile]);
  const discard = async () => {
    const yes = await confirmed({ title: `Discard ${changes === 1 ? "this change" : `these ${changes} changes`}?`, body: `${runFile} is then set up as it is in its folder. This cannot be undone.`, action: "Discard", danger: true });
    if (yes) resetDraft();
  };
  const { setMenu } = useMenu();
  const assistant = useAssistant();
  // The run file and its check matter where a run is put together, or once something was changed.
  const setting = every || PREPARING.has(screen) || changes > 0;
  return (
    <header className="flex min-h-[var(--topbar-height)] shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-surface/90 px-3 py-2.5 backdrop-blur md:px-4 lg:px-6">
      <button className="-ml-1 grid size-10 place-items-center rounded-md text-text-2 hover:bg-surface-2 md:hidden" onClick={() => setMenu(true)} aria-label="Open the list of screens">
        <Menu size={20} />
      </button>
      <div className="order-last flex w-full min-w-0 items-center gap-2 md:order-none md:w-auto md:max-w-[29rem] md:flex-1">
        <Select
          className="min-w-0 flex-1"
          label="Book"
          value={workspace ?? ""}
          onChange={(value) => { setWorkspace(value || null); setOpenRun(null); }}
          options={[...(workspace ? [] : [["", workspaces.isPending ? "Loading…" : "No book yet"] as [string, string]]), ...list.map((w): [string, string] => [w.id, w.name])]}
        />
        {setting && <span className="text-text-3" aria-hidden="true">/</span>}
        {setting && <Select
          className="min-w-0 flex-1"
          value={runFile ?? ""}
          disabled={!workspace}
          onChange={(value) => setRunFile(value || null)}
          label="Run file"
          options={[["", "Choose a run file"], ...listed]}
        />}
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
        {workspace && runFile && scope.data && <span className="hidden 2xl:inline-flex"><ScopeState scope={scope.data.scope} /></span>}
        {setting && <Button variant={PREPARING.has(screen) ? "primary" : "secondary"} icon={<Play size={15} />} disabled={!ready} onClick={review} title="Check the run and its inputs without projecting, then approve and start it">
          Check and run
        </Button>}
        {!assistant.open && <Button
          icon={<MessageSquareText size={15} className="text-accent-text" aria-hidden="true" />}
          aria-keyshortcuts="Control+K Meta+K"
          title={`Ask in your own words (${keys("K")})`}
          onClick={() => assistant.show()}
        >
          Ask
          <kbd className="hidden rounded border border-border-strong/50 px-1 font-sans text-[11px] leading-4 text-text-2 lg:inline">{keys("K")}</kbd>
        </Button>}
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
  const screen = useScreen();
  // An edit made before the stored changes arrive would replace them.
  if (workspace && runFile) {
    if (!known(saved)) return saved?.state === "unread" ? null : <Spinner label="Loading your changes" />;
    if (described.data) return <>{children}</>;
    return described.error ? <Unread what={runFile} error={described.error} retry={described.refetch} busy={described.isFetching} /> : <Spinner label={`Reading ${runFile}`} />;
  }
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={titleOf(screen)} />
      <div className="rounded-2xl border border-border bg-surface shadow-[var(--shadow-1)]">
        <Empty
          title={workspace ? "Choose a run file" : "Choose the book to work on"}
          action={
            <Button variant="primary" icon={<FolderOpen size={15} />} onClick={() => navigate("workspace")}>
              Open Books
            </Button>
          }
        >
          This screen changes one run file of one book. Choose both in the bar above, or open Books to add your own or try a demo.
        </Empty>
      </div>
    </div>
  );
}
