// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AskPage } from "@/agents/Ask";
import { MovementCharts } from "@/agents/Charts";
import { Explore, exploring } from "@/agents/Explore";
import { dateTime } from "@/agents/lib/format";
import { mount, service, settle, summary } from "@/agents/testing";
import type { BasesView, EngineRun, EvidenceItem, MovementBridge, RunDescription, Waterfall } from "@/agents/types";
import { WaterfallView } from "@/agents/Waterfall";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());

const run = (run_id: string, valuation_date: string, product = "TERM") => ({
  run_id, valuation_date, products: [product], status: "completed", run_type: "Valuation", purpose: "", created_at: valuation_date,
}) as unknown as EngineRun;
const runs = [run("t-2024", "2024-12-31"), run("t-2025", "2025-12-31"), run("t-2023", "2023-12-31"), run("ul", "2025-12-31", "UNIT_LINKED")];
const figure = (id: string, label: string, value: number, run_ids: string[]) => ({
  evidence_id: id, label, value, shape: "scalar", unit: "currency", measure: "best_estimate", basis: "be",
  filters: { product: "TERM" }, provenance: { run_ids },
}) as unknown as EvidenceItem;
const bases = ({ product, run_a, run_b }: { product: string; run_a: string; run_b: string }) => ({ product, run_a, run_b, rows: [{
  basis: "Best estimate", measure: "best_estimate", label: "Reserve", column: null, note: null, percentage: null,
  opening: figure("o", "Opening reserve", 1e6, [run_a]), closing: figure("c", "Closing reserve", 3e6, [run_b]), movement: figure("m", "Movement of the reserve", 2e6, [run_a, run_b]),
}] }) as unknown as BasesView;
const api = () => ({ runs: async () => runs, bases: vi.fn(async (pair: Parameters<typeof bases>[0]) => bases(pair)), threads: async () => [] });
const chosen = (label: string) => [...screen.host.querySelectorAll("label")].find((l) => l.textContent?.startsWith(label))!.querySelector("select")!;
const open = () => new URLSearchParams(window.location.search).get("explore") ?? "";

it("opens on the last two dates, and keeps what the reader chooses in the address", async () => {
  const calls = api();
  screen = await mount(<Explore at="TERM" />, service(calls));
  expect(calls.bases).toHaveBeenLastCalledWith({ product: "TERM", run_a: "t-2024", run_b: "t-2025" });
  expect(screen.text()).toContain("Measured balances rose");
  await act(async () => { const s = chosen("Opening"); s.value = "t-2023"; s.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(open()).toBe("TERM,t-2023,t-2025");
  await screen.show(<Explore at={open()} />);
  expect(calls.bases).toHaveBeenLastCalledWith({ product: "TERM", run_a: "t-2023", run_b: "t-2025" });
  calls.bases.mockClear();
  await screen.show(<Explore at={exploring("TERM", "t-2025", "t-2023")} />);
  expect(screen.text()).toContain("must be earlier");
  expect(calls.bases).not.toHaveBeenCalled();
});

it("opens on the last two that were made when they have one date, and says what is left out", async () => {
  const calls = { ...api(), runs: async () => [{ ...run("b", "2025-12-31"), purpose: "Higher mortality", created_at: "2" }, { ...run("a", "2025-12-31"), purpose: "First run", created_at: "1" }],
    studioRuns: async () => ({ reading: false, left_out: [{ name: "Old run", reason: "Its input policies.csv has changed since. Run it again to use it here." }] }) };
  screen = await mount(<Explore at="" />, service(calls));
  expect(calls.bases).toHaveBeenLastCalledWith({ product: "TERM", run_a: "a", run_b: "b" });
  expect(chosen("Closing").selectedOptions[0].textContent).toBe(`${dateTime("2025-12-31")} · Higher mortality`);
  expect(screen.text()).toContain("“Old run” is not listed. Its input policies.csv has changed since.");
});

it("says why nothing can be shown, and gives the button that helps", async () => {
  const calls = { ...api(), runs: async () => [] as EngineRun[], ladders: async () => ({ ladders: [] }) as never, movement: async () => ({ bridges: [] }) as never, answers: async () => [] };
  const helps = async (button: string, address: string) => { await screen.click(button); expect(window.location.pathname + window.location.search).toBe(address); };
  screen = await mount(<Explore at="" />, service(calls));
  expect(screen.text()).toContain("No valuation yet");
  await helps("Start on Home", "/");
  await screen.close();
  screen = await mount(<Explore at="" />, service({ ...calls, runs: async () => [{ ...run("a", "2025-12-31"), purpose: "First run" }] }));
  expect(screen.text()).toContain("There is one valuation of Term, “First run”.");
  await screen.click("Shocks");
  expect(screen.text()).toContain("Every run of Term has one case alone.");
  await helps("Add a case", "/setup");
  await screen.click("Compare answers");
  await helps("Ask a question", "/ask?thread=new");
  await screen.close();
  screen = await mount(<Explore at={exploring("TERM", "t-2025", "t-2023")} />, service({ ...calls, runs: async () => runs }));
  await screen.click("Swap them");
  await screen.show(<Explore at={open()} />);
  expect(calls.bases).toHaveBeenLastCalledWith({ product: "TERM", run_a: "t-2023", run_b: "t-2025" });
  await screen.click("Movement");
  await helps("Compare the two runs", "/compare");
});

it("asks about a figure together with the two valuations on the page", async () => {
  const ask = vi.fn(async () => summary("new-thread", { status: "running" }));
  const calls = { ...api(), ask };
  screen = await mount(<Explore at="TERM" />, service(calls));
  await screen.click("Ask about this");
  expect(window.location.pathname + window.location.search).toBe("/ask?thread=new");
  await screen.show(<AskPage id="new" />);
  const text = screen.host.querySelector("textarea")!.value;
  expect(text).toMatch(/^Explain .*reserve.* for .*Term.*\.$/i);
  const about = screen.host.querySelector('[aria-label="What the question is about"]')!.textContent;
  expect(about).toContain(dateTime("2024-12-31"));
  expect(about).toContain(dateTime("2025-12-31"));
  await act(async () => { screen.host.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); });
  await settle();
  expect(ask).toHaveBeenCalledWith(expect.objectContaining({ question: text, thread_id: null, selection: {
    kind: "run_pair", product: "TERM", workspace_id: "test", opening_run_id: "t-2024", closing_run_id: "t-2025", measure: "best_estimate", basis: "be",
  } }));
});

it("does not send a question about a valuation that is gone until it is removed", async () => {
  const calls = api();
  screen = await mount(<Explore at="TERM" />, service(calls));
  await screen.click("Ask about this");
  calls.runs = async () => runs.slice(1);
  await screen.refetch("runs");
  await screen.show(<AskPage id="new" />);
  expect(screen.text()).toContain("no longer there");
  expect(screen.button("Ask")?.disabled).toBe(true);
  await screen.click("Remove them");
  expect(screen.button("Ask")?.disabled).toBe(false);
});

const step = (label: string, value: number, run_ids: string[]) => ({
  evidence_id: `${label}-${value}`, label, value, shape: "scalar", unit: "currency", sign_convention: "csm_balance",
  filters: { product: "TERM" }, provenance: { run_ids },
}) as unknown as EvidenceItem;
const steps = (ids: string[]) => [step("opening", -9e6, ids), step("change", 1e6, ids), step("closing", -8e6, ids)];
const held = (currencies: Record<string, string | null>) => service({
  run: async (id) => ({ run_id: id, products: ["TERM"], tables: [], currencies: { Base: { TERM: currencies[id] } } }) as unknown as RunDescription,
});
const waterfall = (ids: string[]) => <WaterfallView title="Movement" data={{ steps: steps(ids), groups: [], closes: true, max_residual: 0,
  max_row_residual: 0, balance: "aoc" } as unknown as Waterfall} />;
const movement = (ids: string[]) => <MovementCharts ctx={{ product: "TERM", select() {} }}
  bridges={[{ measure: "m", label: "Reserve", basis: "BE", closes: true, residual: null,
    steps: steps(ids).map((evidence) => ({ name: evidence.label, evidence })) } as unknown as MovementBridge]} />;

it.each([["a waterfall", waterfall], ["a movement chart", movement]])("%s names the recorded currency and where its axis is", async (_, chart) => {
  screen = await mount(chart(["a"]), held({ a: "INR" }));
  expect(screen.text()).toContain("Values in INR millions.");
  // Both balances are negative, so the whole axis is below zero.
  expect(screen.text()).toContain("The axis does not include zero.");
  await screen.close();
  screen = await mount(chart(["a"]), held({ a: null }));
  expect(screen.text()).toContain("Values in $ millions.");
  await screen.close();
  screen = await mount(chart(["a", "b"]), held({ a: "GBP", b: "INR" }));
  expect(screen.text()).toContain("Values in GBP and INR millions.");
  await screen.close();
  screen = await mount(chart(["a"]), service({}));
  expect(screen.text()).toContain("Values in millions.");
});
