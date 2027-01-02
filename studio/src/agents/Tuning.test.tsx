// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { mount, service } from "@/agents/testing";
import type { ExperimentCatalog, ExperimentDetail, PairwiseReport } from "@/agents/types";
import { Trial } from "./Tuning";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());

const catalog: ExperimentCatalog = { experiments: [], targets: ["world", "workspace"], settings: [
  { setting: "graph.step_limit", label: "Graph step limit", kind: "integer", minimum: 1, maximum: 200, choices: [] },
  { setting: "prompt.critic", label: "Critic prompt", kind: "prompt", minimum: null, maximum: null, choices: [] },
] };
const started = { id: "trial-1", name: "Graph step limit", status: "running" as const, targets: ["world" as const], error: null };
const admin = { user: "demo-admin", role: "admin" as const };
async function put(element: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), "value")!.set!.call(element, value);
    element.dispatchEvent(new Event(element instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
  });
}

it("lets only an administrator start a trial", async () => {
  screen = await mount(<Trial id="" />, service({ experiments: async () => catalog }));
  expect(screen.text()).toContain("Only an administrator can start a trial");
  expect(screen.host.querySelector("form")).toBeNull();
});

it("sends a number as a number and new instructions as a file, and opens the trial", async () => {
  const startExperiment = vi.fn(async () => started);
  screen = await mount(<Trial id="" />, service({ experiments: async () => catalog, startExperiment }), admin);
  expect(screen.button("Start the trial")!.disabled).toBe(true);
  await put(screen.host.querySelector("select")!, "graph.step_limit");
  await put(screen.host.querySelector<HTMLInputElement>('input[type="number"]')!, "40");
  await screen.click("Start the trial");
  expect(startExperiment).toHaveBeenLastCalledWith({
    spec: { name: "Graph step limit", targets: ["world"], overrides: [{ setting: "graph.step_limit", value: 40 }] }, prompt_files: [],
  });
  expect(window.location.pathname + window.location.search).toBe("/tuning?experiment=trial-1");
  await put(screen.host.querySelector("select")!, "prompt.critic");
  await put(screen.host.querySelector("textarea")!, "Be strict.");
  await screen.click("Start the trial");
  expect(startExperiment).toHaveBeenLastCalledWith({
    spec: { name: "Critic prompt", targets: ["world"], overrides: [{ setting: "prompt.critic", value: "critic.md" }] },
    prompt_files: [{ filename: "critic.md", text: "Be strict." }],
  });
});

it("says which measure got worse, and gives the change to make", async () => {
  const seen = { status: "answered", expectation_met: true, audit_verdict: "pass", seconds: 1, tokens: null, problems: [] };
  const pairwise: PairwiseReport = {
    commit: "", dataset_digest: "", targets: ["world"], no_regression: false, narrative_quality: "not judged", inactive_settings: [],
    metrics: [{ name: "traceability", unit: "rate", baseline: 1, variant: 0.9, threshold: 1, rule: ">=", no_regression: false }],
    examples: [{ id: "q1", target: "world", baseline: seen, variant: { ...seen, expectation_met: false, problems: ["No figure was cited"] } }],
  };
  const detail: ExperimentDetail = { summary: { ...started, status: "completed" }, spec: { name: "", targets: ["world"], overrides: [] },
    pairwise, promotion: [{ file: "config.py", diff: "-25\n+40" }] };
  screen = await mount(<Trial id="trial-1" />, service({ experiments: async () => catalog, experiment: async () => detail }), admin);
  expect(screen.text()).toContain("At least one measure got worse");
  expect(screen.text()).toContain("Yes → No");
  expect(screen.text()).toContain("No figure was cited");
  expect(screen.host.querySelector("pre")?.textContent).toBe("-25\n+40");
});
