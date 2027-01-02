import * as Tooltip from "@radix-ui/react-tooltip";
import { useQueryClient } from "@tanstack/react-query";
import { Suspense, useEffect, useRef, type ComponentType } from "react";
import { ConfirmHost } from "@/components/confirm";
import { ReasonHost } from "@/features/Trace";
import { HomeScreen } from "@/features/Home";
import { DOCKED, useMedia } from "@/hooks/useMedia";
import { Guide } from "@/shell/Guide";
import { Fence, late } from "@/shell/late";
import { titleOf, useScreen, type ScreenId } from "@/shell/router";
import { Locked, SessionBar, useDraftSync } from "@/shell/SessionBar";
import { Sidebar, TopBar } from "@/shell/Shell";
import { useAssistant } from "@/store/assistant";
import { useConnection } from "@/store/connection";

// Home paints first. The other screens come in their own files and are fetched while it is read.
const LOAD = {
  workspace: () => import("@/features/Workspace").then((m) => m.WorkspaceScreen),
  import: () => import("@/features/Import").then((m) => m.ImportScreen),
  setup: () => import("@/features/Setup").then((m) => m.SetupScreen),
  product: () => import("@/features/Product").then((m) => m.ProductScreen),
  assumptions: () => import("@/features/Assumptions").then((m) => m.AssumptionsScreen),
  policies: () => import("@/features/Policies").then((m) => m.PoliciesScreen),
  results: () => import("@/features/Results").then((m) => m.ResultsScreen),
  compare: () => import("@/features/Compare").then((m) => m.CompareScreen),
  audit: () => import("@/features/Audit").then((m) => m.AuditScreen),
  packs: () => import("@/features/ReviewPack").then((m) => m.ReviewPackScreen),
  builds: () => import("@/features/Builds").then((m) => m.BuildsScreen),
  operations: () => import("@/features/Operations").then((m) => m.OperationsScreen),
  ask: () => import("@/agents/Ask").then((m) => m.AskScreen),
  answers: () => import("@/agents/Review").then((m) => m.ReviewScreen),
  tuning: () => import("@/agents/Tuning").then((m) => m.TuningScreen),
  ai: () => import("@/features/AiSettings").then((m) => m.AiSettingsScreen),
} satisfies Record<Exclude<ScreenId, "home">, () => Promise<ComponentType>>;

const SCREENS = {
  home: HomeScreen,
  ...Object.fromEntries(Object.entries(LOAD).map(([id, load]) => [id, late<object>(load)])),
} as unknown as Record<ScreenId, ComponentType>;
const loadPanel = () => import("@/assistant/Panel").then((m) => m.AssistantPanel);
const Panel = late(loadPanel);

function useFetchAhead() {
  useEffect(() => {
    const later = setTimeout(() => [loadPanel, ...Object.values(LOAD)].forEach((load) => void load().catch(() => undefined)), 1200);
    return () => clearTimeout(later);
  }, []);
}

/** Ctrl+K opens the assistant with the cursor in its box, and closes it from there. */
function useAskKey() {
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== "k") return;
      event.preventDefault();
      const { open, show, hide } = useAssistant.getState();
      if (open && document.activeElement?.closest("[data-assistant]")) hide();
      else show();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, []);
}

/** What the assistant made or ran is on every screen at once, also while its panel is closed. */
function useAssistantNews() {
  const client = useQueryClient();
  const news = useAssistant((s) => s.items.map((i) => (i.is === "run" ? i.run.run_id + i.run.status : i.is === "tools" ? i.steps.filter((t) => t.status === "done").length : "")).join() + s.state);
  useEffect(() => {
    if (/\d/.test(news)) for (const key of ["workspaces", "runs", "run", "packs", "catalog", "builds"]) void client.invalidateQueries({ queryKey: [key] });
  }, [news, client]);
}

/** Focus follows to a page that was just opened, so the keyboard and a screen reader start there. */
function usePageFocus(screen: ScreenId) {
  const page = useRef<HTMLElement>(null);
  const shown = useRef(screen);
  useEffect(() => {
    document.title = `${titleOf(screen)} · AVK Valuation Studio`;
    if (shown.current === screen) return;
    shown.current = screen;
    if (!page.current?.contains(document.activeElement)) page.current?.focus({ preventScroll: true });
  }, [screen]);
  return page;
}

export function App() {
  const screen = useScreen();
  const page = usePageFocus(screen);
  const Screen = SCREENS[screen];
  const locked = useConnection((s) => s.state === "locked");
  const asking = useAssistant((s) => s.open);
  const docked = useMedia(DOCKED);
  const roomy = useMedia("(min-width: 1600px)");
  const desktop = useMedia("(min-width: 1024px)");
  useDraftSync();
  useFetchAhead();
  useAskKey();
  useAssistantNews();
  if (locked) return <Locked />;
  return (
    <Tooltip.Provider>
      <button onClick={() => page.current?.focus()} className="fixed top-2 left-2 z-50 -translate-y-20 rounded-md bg-accent px-4 py-2 font-medium text-on-accent focus-visible:translate-y-0">Skip to the page</button>
      <div className="flex h-full">
        <Sidebar narrow={!desktop || (asking && docked && !roomy)} />
        <div className="flex min-w-0 flex-1 flex-col">
          <TopBar />
          <SessionBar />
          <main ref={page} tabIndex={-1} aria-label={titleOf(screen)} className="focus:outline-none paper scroll-thin min-h-0 flex-1 overflow-auto p-3 md:p-4 lg:p-6">
            <Guide />
            <div key={screen} className="rise @container/main mx-auto max-w-[1680px]">
              <Fence what={titleOf(screen)}>
                <Suspense fallback={<div className="h-28 animate-pulse rounded-2xl bg-surface/70" aria-busy="true" />}>
                  <Screen />
                </Suspense>
              </Fence>
            </div>
          </main>
        </div>
        {asking && (
          <Fence what="The assistant">
            <Suspense fallback={null}>
              <Panel docked={docked} />
            </Suspense>
          </Fence>
        )}
      </div>
      <ConfirmHost />
      <ReasonHost />
    </Tooltip.Provider>
  );
}
