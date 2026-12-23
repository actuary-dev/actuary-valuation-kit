// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import type { EvidenceItem, MovementBridge, RunDescription, Waterfall } from "@/api/types";
import { mount, service } from "@/testing/harness";
import { MovementCharts } from "./ExplorerCharts";
import { WaterfallView } from "./Waterfall";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(async () => { await screen.close(); });

const step = (label: string, value: number, run_ids: string[]) => ({
  evidence_id: `${label}-${value}`, label, value, shape: "scalar", unit: "currency", sign_convention: "csm_balance",
  filters: { product: "TERM" }, provenance: { run_ids },
}) as unknown as EvidenceItem;
const steps = (runs: string[]) => [step("opening", -9e6, runs), step("change", 1e6, runs), step("closing", -8e6, runs)];
const calls = (held: Record<string, string | null>) => service({
  run: async (id) => ({ run_id: id, products: ["TERM"], tables: [], currencies: { Base: { TERM: held[id] } } }) as unknown as RunDescription,
});
const waterfall = (runs: string[]) => <WaterfallView title="Movement" data={{ steps: steps(runs), groups: [], closes: true, max_residual: 0,
  max_row_residual: 0, balance: "aoc" } as unknown as Waterfall} />;
const movement = (runs: string[]) => <MovementCharts ctx={{ product: "TERM", select() {}, ask() {} }}
  bridges={[{ measure: "m", label: "Reserve", basis: "BE", closes: true, residual: null,
    steps: steps(runs).map((evidence) => ({ name: evidence.label, evidence })) } as unknown as MovementBridge]} />;

it.each([["a waterfall", waterfall], ["a movement chart", movement]])("%s names the recorded currency and where its axis is", async (_, chart) => {
  screen = await mount(chart(["a"]), calls({ a: "INR" }));
  expect(screen.text()).toContain("Values in INR millions.");
  // Both balances are negative, so the whole axis is below zero.
  expect(screen.text()).toContain("The axis does not include zero.");
  await screen.close();
  screen = await mount(chart(["a"]), calls({ a: null }));
  expect(screen.text()).toContain("Values in $ millions.");
  await screen.close();
  screen = await mount(chart(["a", "b"]), calls({ a: "GBP", b: "INR" }));
  expect(screen.text()).toContain("Values in GBP and INR millions.");
  await screen.close();
  screen = await mount(chart(["a"]), service({}));
  expect(screen.text()).toContain("Values in millions.");
});
