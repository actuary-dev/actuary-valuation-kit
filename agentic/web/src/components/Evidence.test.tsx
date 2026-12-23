// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import type { EvidenceItem, Run, RunDescription } from "@/api/types";
import { mount, service } from "@/testing/harness";
import { EvidenceDrawer } from "./Evidence";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(async () => { await screen.close(); vi.restoreAllMocks(); });

it("looks up the producing runs once each, after it knows them", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  const runs = vi.fn(async () => [] as Run[]);
  const run = vi.fn(async (run_id: string) => ({ run_id, kind: "engine_run", run_type: "Valuation", products: ["TERM"],
    valuation_date: "2025-12-31", status: "completed", tables: [], settings: {} }) as unknown as RunDescription);
  const item = { evidence_id: "ev_1", label: "Reserve", shape: "scalar", value: 1, unit: "currency", sign_convention: "csm_balance",
    provenance: { run_ids: ["run_a", "run_b"], tool: "actuarial-data/get_measure", computed_at: "2026-01-01T00:00:00Z" } } as unknown as EvidenceItem;
  screen = await mount(<EvidenceDrawer selected={{ id: "ev_1", item }} onClose={() => {}} />, service({ run, runs }));
  expect(run).toHaveBeenCalledTimes(2);
  expect(runs).toHaveBeenCalledTimes(2);
  for (const [filters] of runs.mock.calls as unknown as [{ product?: string }][]) expect(filters.product).toBe("TERM");
  expect(warn).not.toHaveBeenCalled();
  expect(document.body.textContent).toContain("CSM balance");
  expect(document.body.textContent).toContain("Unit$");
});

it("gives the unit in the currency the runs recorded, and no sign for a run it cannot read", async () => {
  const item = { evidence_id: "ev_1", label: "Reserve", shape: "scalar", value: 1, unit: "currency", sign_convention: "csm_balance",
    filters: { product: "TERM", case: "Base" },
    provenance: { run_ids: ["run_a"], tool: "t", computed_at: "2026-01-01T00:00:00Z" } } as unknown as EvidenceItem;
  const described = { run_id: "run_a", products: ["TERM"], tables: [], currencies: { Base: { TERM: "INR" } } } as unknown as RunDescription;
  const node = <EvidenceDrawer selected={{ id: "ev_1", item }} onClose={() => {}} />;
  screen = await mount(node, service({ run: async () => described, runs: async () => [] }));
  expect(document.body.textContent).toContain("UnitINR");
  await screen.close();
  screen = await mount(node, service({ run: async () => { throw new Error("gone"); }, runs: async () => [] }));
  expect(document.body.textContent).toContain("UnitAmount");
});
