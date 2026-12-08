import { create } from "zustand";
import { persist } from "zustand/middleware";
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

interface StudioState {
  workspace: string | null;
  runFile: string | null;
  theme: Theme;
  drafts: Record<string, Draft>;
  openRun: string | null;
  compare: [string | null, string | null];
  auditRun: string | null;
  setWorkspace: (workspace: string | null, runFile?: string | null) => void;
  setRunFile: (runFile: string | null) => void;
  setTheme: (theme: Theme) => void;
  updateDraft: (change: (draft: Draft) => Draft) => void;
  resetDraft: () => void;
  loadDraft: (workspace: string, runFile: string, draft: Draft) => void;
  setOpenRun: (id: string | null) => void;
  setCompare: (pair: [string | null, string | null]) => void;
  setAuditRun: (id: string | null) => void;
}

export const draftKey = (workspace: string | null, runFile: string | null) => `${workspace ?? ""}::${runFile ?? ""}`;

export const useStudio = create<StudioState>()(
  persist(
    (set, get) => ({
      workspace: null,
      runFile: null,
      theme: "light",
      drafts: {},
      openRun: null,
      compare: [null, null],
      auditRun: null,
      setWorkspace: (workspace, runFile = null) => set({ workspace, runFile }),
      setRunFile: (runFile) => set({ runFile }),
      setTheme: (theme) => set({ theme }),
      updateDraft: (change) => {
        const key = draftKey(get().workspace, get().runFile);
        const current = get().drafts[key] ?? emptyDraft();
        set({ drafts: { ...get().drafts, [key]: change(current) } });
      },
      resetDraft: () => {
        const key = draftKey(get().workspace, get().runFile);
        const drafts = { ...get().drafts };
        delete drafts[key];
        set({ drafts });
      },
      loadDraft: (workspace, runFile, draft) =>
        set({ workspace, runFile, drafts: { ...get().drafts, [draftKey(workspace, runFile)]: draft } }),
      setOpenRun: (openRun) => set({ openRun }),
      setCompare: (compare) => set({ compare }),
      setAuditRun: (auditRun) => set({ auditRun }),
    }),
    { name: "avk-studio", version: 1 },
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
