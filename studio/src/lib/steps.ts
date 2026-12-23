import type { Draft } from "@/store/studio";

export type PrepareScreen = "workspace" | "setup" | "product" | "assumptions" | "policies";

/** How far one numbered screen has come. Only a passed check says that a step is complete: it
 * reads every setting, table and policy. Until then a step shows the changes made on it. */
export type Step = { state: "open" } | { state: "edited"; changes: number } | { state: "done" };

export function prepareSteps(picked: boolean, draft: Draft, checked: boolean): Record<PrepareScreen, Step> {
  const changes: Record<Exclude<PrepareScreen, "workspace">, number> = {
    setup: Object.keys(draft.settings).length + Object.keys(draft.files).length,
    product: Object.values(draft.parameters).reduce((n, values) => n + Object.keys(values).length, 0),
    assumptions: Object.keys(draft.tables).length,
    policies: draft.scope === "selected" ? 1 : 0,
  };
  const step = (n: number): Step => (!picked ? { state: "open" } : checked ? { state: "done" } : n ? { state: "edited", changes: n } : { state: "open" });
  return {
    workspace: picked ? { state: "done" } : { state: "open" },
    setup: step(changes.setup),
    product: step(changes.product),
    assumptions: step(changes.assumptions),
    policies: step(changes.policies),
  };
}
