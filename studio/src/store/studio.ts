import { create } from "zustand";
import type { Part } from "@/lib/questions";
import { createJSONStorage, persist } from "zustand/middleware";
import type { Setup, TableEdit } from "@/api/types";

/** Everything the studio changes around one workspace run file, before it runs. */
export interface Draft {
  label: string;
  settings: Record<string, unknown>;
  parameters: Record<string, Record<string, number>>;
  tables: Record<string, TableEdit>;
  files: Record<string, TableEdit>;
  scope: "all" | "selected";
  selected: string[];
}

export const emptyDraft = (): Draft => ({
  label: "",
  settings: {},
  parameters: {},
  tables: {},
  files: {},
  scope: "all",
  selected: [],
});

export type Theme = "light" | "dark";

/** Where a draft stands against the copy the studio keeps.
 *
 *   loading  -> saved | unread             the stored copy arrived, or could not be read
 *   unread   -> loading                    the person asks again
 *   saved    -> unsaved -> saving          an edit, then its save after a pause
 *   saving   -> saved | unsaved            stored, or edited again or not answered meanwhile
 *   saving   -> refused | conflict         not accepted, or another tab saved first
 *   refused  -> unsaved | saving           another edit, or the person tries again
 *   conflict -> saved | unsaved            only by choosing one of the two copies
 *
 * `revision` is the stored version the edits started from; null when it must be asked first. */
export type Saved = { revision: number | null } & (
  | { state: "loading" | "saved" | "unsaved" | "saving" | "conflict" }
  | { state: "unread" | "refused"; problem: string }
);

/** Whether the draft on screen is known: before that, an edit would replace what is stored. */
export const known = (saved: Saved | undefined) => !!saved && saved.state !== "loading" && saved.state !== "unread";

interface StudioState {
  workspace: string | null;
  runFile: string | null;
  theme: Theme;
  /** Whether the list of screens shows every one, or only what a newcomer needs. */
  every: boolean;
  setEvery: (every: boolean) => void;
  /** Drafts of this page, in memory only: the studio stores them (see store/drafts.ts). */
  drafts: Record<string, Draft>;
  saved: Record<string, Saved>;
  openRun: string | null;
  compare: [string | null, string | null];
  auditRun: string | null;
  /** The table of the open run to show first, as when a figure is followed to its source. */
  openTable: string | null;
  /** The part of a run to show once, when a question asked for just that. */
  part: Part | null;
  auditPolicy: string | null;
  setWorkspace: (workspace: string | null, runFile?: string | null) => void;
  setRunFile: (runFile: string | null) => void;
  setTheme: (theme: Theme) => void;
  updateDraft: (change: (draft: Draft) => Draft) => void;
  resetDraft: () => void;
  loadDraft: (workspace: string, runFile: string, draft: Draft) => void;
  setOpenRun: (id: string | null) => void;
  setCompare: (pair: [string | null, string | null]) => void;
  setAuditRun: (id: string | null) => void;
  setOpenTable: (table: string | null) => void;
  setPart: (part: Part | null) => void;
  setAuditPolicy: (policy: string | null) => void;
  mark: (key: string, saved: Saved, draft?: Draft) => void;
  /** Forget every draft and what was being worked on, as when the session ends. */
  forget: () => void;
}

const THEME = "avk-studio-theme";
const EVERY = "avk-studio-all-screens";
/** The store of earlier versions, which kept drafts in the browser. */
export const LEGACY = "avk-studio";

function firstTheme(): Theme {
  try {
    const old = JSON.parse(localStorage.getItem(LEGACY) ?? "null")?.state?.theme;
    const chosen = localStorage.getItem(THEME) ?? old;
    // index.html decides the same way before anything is drawn.
    return (chosen ? chosen === "dark" : window.matchMedia?.("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
  } catch {
    return "light";
  }
}

export const draftKey = (workspace: string | null, runFile: string | null) => `${workspace ?? ""}::${runFile ?? ""}`;
export const splitKey = (key: string): [string, string] => [key.slice(0, key.indexOf("::")), key.slice(key.indexOf("::") + 2)];

export const useSaved = () => useStudio((s) => s.saved[draftKey(s.workspace, s.runFile)]);

export const useStudio = create<StudioState>()(
  persist(
    (set, get) => ({
      workspace: null,
      runFile: null,
      theme: firstTheme(),
      every: localStorage.getItem(EVERY) === "1",
      setEvery: (every) => {
        localStorage.setItem(EVERY, every ? "1" : "0");
        set({ every });
      },
      drafts: {},
      saved: {},
      openRun: null,
      compare: [null, null],
      auditRun: null,
      openTable: null,
      part: null,
      auditPolicy: null,
      setWorkspace: (workspace, runFile = null) => set({ workspace, runFile }),
      setRunFile: (runFile) => set({ runFile }),
      setTheme: (theme) => {
        localStorage.setItem(THEME, theme);
        set({ theme });
      },
      updateDraft: (change) => {
        const key = draftKey(get().workspace, get().runFile);
        const current = get().drafts[key] ?? emptyDraft();
        const held = get().saved[key];
        if (held && !known(held)) return;
        const revision = held?.revision ?? null;
        set({
          drafts: { ...get().drafts, [key]: change(current) },
          saved: { ...get().saved, [key]: { revision, state: held?.state === "conflict" ? "conflict" : "unsaved" } },
        });
      },
      resetDraft: () => get().updateDraft(emptyDraft),
      loadDraft: (workspace, runFile, draft) => {
        set({ workspace, runFile });
        get().updateDraft(() => draft);
      },
      mark: (key, saved, draft) =>
        set({
          saved: { ...get().saved, [key]: saved },
          ...(draft ? { drafts: { ...get().drafts, [key]: draft } } : {}),
        }),
      forget: () => set({ workspace: null, runFile: null, drafts: {}, saved: {}, openRun: null, compare: [null, null], auditRun: null }),
      setOpenRun: (openRun) => set({ openRun }),
      setCompare: (compare) => set({ compare }),
      setAuditRun: (auditRun) => set({ auditRun }),
      setOpenTable: (openTable) => set({ openTable }),
      setPart: (part) => set({ part }),
      setAuditPolicy: (auditPolicy) => set({ auditPolicy }),
    }),
    {
      // What is open survives a reload of this tab. It holds names of books and runs, so it
      // ends with the tab; edits and selected policies are never written to the browser.
      name: "avk-studio-view",
      version: 1,
      storage: createJSONStorage(() => sessionStorage),
      partialize: ({ workspace, runFile, openRun, compare, auditRun }) => ({ workspace, runFile, openRun, compare, auditRun }),
    },
  ),
);

export function useDraft(): Draft {
  return useStudio((s) => s.drafts[draftKey(s.workspace, s.runFile)]) ?? EMPTY;
}
const EMPTY = emptyDraft();

/** The number of separate changes a draft makes, for badges. */
export function draftChanges(draft: Draft): number {
  return (
    Object.keys(draft.settings).length +
    Object.values(draft.parameters).reduce((n, values) => n + Object.keys(values).length, 0) +
    Object.keys(draft.tables).length +
    Object.keys(draft.files).length +
    (draft.scope === "selected" ? 1 : 0)
  );
}

export function toSetup(workspace: string, runFile: string, draft: Draft): Setup {
  return {
    workspace,
    run_file: runFile,
    label: draft.label,
    settings: draft.settings,
    parameters: draft.parameters,
    tables: draft.tables,
    files: draft.files,
    policies: draft.scope === "selected" ? draft.selected : null,
  };
}

export function fromSetup(setup: Setup): Draft {
  return {
    label: setup.label ? `${setup.label} (copy)` : "",
    settings: setup.settings ?? {},
    parameters: setup.parameters ?? {},
    tables: setup.tables ?? {},
    files: setup.files ?? {},
    scope: setup.policies ? "selected" : "all",
    selected: setup.policies ?? [],
  };
}
