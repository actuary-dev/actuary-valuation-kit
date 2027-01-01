import { create } from "zustand";
import { qs, request } from "@/api/client";
import type { Job, Setup, Workspace } from "@/api/types";
import { active } from "@/lib/status";
import { approveScope, freezeScope, runScope, usable, type RunScope } from "@/api/scopes";
import { loadDraft, saveAll } from "./drafts";
import { draftChanges, draftKey, emptyDraft, fromSetup, known, toSetup, useStudio } from "./studio";

/** One press from a question to a run. The press approves the run file as it stands, so this
 * only starts a run that has no edits, passed its check and is not expected to take long.
 * Anything else is left for the person to read in the review.
 *
 *   idle -> checking -> started        the run is open in Results
 *   checking -> review                 edits, a long run or a failed check: the review is needed
 *   checking -> failed                 no answer, or a refusal */
export type Outcome = { is: "started"; run: string } | { is: "review" };

export interface Asked {
  label: string;
  settings: Record<string, unknown>;
  /** The setup of a finished run that the question is about. Without it, it is about the run file as it stands. */
  from?: Setup;
}

interface QuickRun {
  /** The question or run file under way, or null. */
  busy: string | null;
  problem: string | null;
  /** `change` is what the pressed question itself names, for example one shocked case. */
  start: (workspace: string, file: string, name: string, change?: Asked) => Promise<Outcome | null>;
  clear: () => void;
}

const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));
const LONG = 180; // seconds: a longer run is worth reading about first

/** Whether a run may start on the press alone. Notes of the check are shown with its result. */
export const clean = (scope: RunScope, asked = 0) => usable(scope) && scope.changes.length <= asked && (scope.timing?.high ?? 0) < LONG;

async function checked(workspace: string, file: string, first: RunScope): Promise<RunScope> {
  let scope = first;
  while (scope.state === "checking") {
    await pause(400);
    scope = (await request<{ scope: RunScope | null }>(`/api/scopes${qs({ workspace, file })}`)).scope ?? scope;
  }
  return scope;
}

export const useQuickRun = create<QuickRun>()((set, get) => ({
  busy: null,
  problem: null,
  clear: () => set({ problem: null }),
  start: async (workspace, file, name, change) => {
    if (get().busy) return null;
    set({ busy: name, problem: null });
    try {
      useStudio.getState().setWorkspace(workspace, file);
      const key = draftKey(workspace, file);
      if (!known(useStudio.getState().saved[key])) await loadDraft(key);
      if (!known(useStudio.getState().saved[key])) throw new Error(`Your changes to ${file} could not be read. Try again.`);
      const draft = useStudio.getState().drafts[key] ?? emptyDraft();
      const own = change?.from ? fromSetup(change.from) : draft;
      if (draftChanges(draft) && !change?.from) return { is: "review" };
      await saveAll();
      const asked = change ? { ...own, label: change.label, settings: { ...own.settings, ...change.settings } } : draft;
      const setup = toSetup(workspace, file, asked);
      const seen = await checked(workspace, file, await freezeScope(setup));
      // This view compares with the stored edits, which a question's own change is never among.
      // Approving and starting send the setup itself, and the server compares with that.
      const scope = change ? { ...seen, stale: [] } : seen;
      if (!clean(scope, change ? draftChanges(own) + Object.keys(change.settings).length : 0)) {
        const same = JSON.stringify(toSetup("", "", { ...draft, label: own.label })) === JSON.stringify(toSetup("", "", own));
        if (change && draftChanges(draft) && !same) throw new Error(`This run needs a look before it starts, and you have changes to ${file} of your own. Run or discard them first.`);
        if (change) useStudio.getState().loadDraft(workspace, file, asked);
        return { is: "review" };
      }
      const approved = await approveScope(scope.id, scope.digest!, "", setup);
      return { is: "started", run: (await runScope(approved.id, approved.digest!, setup)).run.id };
    } catch (error) {
      set({ problem: error instanceof Error ? error.message : String(error) });
      return null;
    } finally {
      set({ busy: null });
    }
  },
}));

const DEMO = { product: "TERM", count: 200, seed: 209, features: false, name: "" };

/** Makes the invented term book and returns its id. */
export async function makeDemo(product = DEMO.product): Promise<string> {
  let job = await request<Job>("/api/workspaces/demo", { method: "POST", body: JSON.stringify({ ...DEMO, product }) });
  while (active(job.status)) {
    await pause(500);
    job = await request<Job>(`/api/jobs/${job.id}`);
  }
  if (job.status !== "completed") throw new Error(job.message || "The demo book was not made. Try again.");
  const folder = (job.result as { folder?: string } | undefined)?.folder;
  const { workspaces } = await request<{ workspaces: Workspace[] }>("/api/workspaces");
  const made = workspaces.find((w) => w.folder === folder);
  if (!made) throw new Error("The demo book was made but is not in the list. Open Books and link it.");
  return made.id;
}
