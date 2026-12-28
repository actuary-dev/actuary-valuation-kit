import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Trace } from "@/api/traces";
import { closeReason, explain, ReasonHost, residual, TraceButton } from "./Trace";

vi.mock("@/shell/router", () => ({ SCREENS: [], GROUPS: [], useScreen: () => "results", navigate: () => {} }));

const flow: Trace = {
  product: "TERM", case: "Base", path: null, measure: "net_cashflows", step: 1, amount: 120.5, currency: "INR",
  file: "TERM_Base_aggregate_output.csv", dictionary: { units: "currency" }, formula: "net_cashflows@reserving",
  expression: "benefits@reserving - premiums@reserving", description: "Outgo less income.",
  components: [{ name: "pv_next", step: 2, output: null, amount: null, description: "Next month's value." }],
  terms: [{ sign: 1, output: "benefits", amount: 200.5 }, { sign: -1, output: "premiums", amount: 80 }],
  terms_sum: 120.5, terms_gap: 1e-14, tables: [{ name: "mortality", file: "mortality.csv", sha256: "ab".repeat(32) }],
  evidence: { file: "TERM_Base_output.csv", policies: 12, missing: 1, total: 118, unresolved: 2.5, other: 18, rows: [{ Policy_Number: "007", net_cashflows: 100 }] },
  replica: { run_file: "run.json", policies: ["007"] }, notes: [],
};
const premiums: Trace = {
  ...flow, measure: "premiums", amount: 80, terms: [], terms_sum: null, terms_gap: null, components: [], evidence: null, replica: null,
  notes: ["No policy evidence: run with Output_seriatim_cf_flag 1 to see the policies."],
};

const detail = {
  run: { id: "r1", label: "Year end", valuation_date: "2026-12-31", created: "2027-01-05T10:00:00Z", policies: 12, run_file: "run.json", currency: "INR", status: "completed" },
  changes: [{ kind: "setting", name: "x", detail: "1 -> 2" }], record: { inputs: { a: {}, b: {} } }, headline: [], audits: [],
};
const weights = { policies: 12, total: 80, other: 30, rows: [{ id: "009", value: 50 }] };
const groups = { columns: ["cohort", "CSM_CLOSING"], all_columns: [], dtypes: {}, rows: [["2025", 60]], total: 3, offset: 0, totals: null };

let root: Root;
let host: HTMLDivElement;
const requests = vi.fn();
const target = { run: "r1", product: "TERM", case: "Base", measure: "net_cashflows", step: 1 };

const text = () => document.body.textContent ?? "";
const press = async (label: RegExp) => {
  const found = [...document.querySelectorAll("button")].find((b) => label.test(b.getAttribute("aria-label") ?? b.textContent ?? ""));
  if (!found) throw new Error("No button " + label);
  await act(async () => found.click());
};
async function until(check: () => void) {
  for (let attempt = 0; attempt < 30; attempt++) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    try { check(); return; } catch (error) { if (attempt === 29) throw error; }
  }
}
async function show(paths = 1) {
  await act(async () => root.render(
    <QueryClientProvider client={new QueryClient()}>
      <TraceButton measure={target.measure} figure={{ is: "traced", target, paths }}>120.5</TraceButton>
      <ReasonHost />
    </QueryClientProvider>,
  ));
  await press(/^Why: /);
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  requests.mockReset().mockImplementation(async (url: string) => {
    const body = url.includes("/weights") ? weights : url.includes("/trace") ? (url.includes("measure=premiums") ? premiums : flow) : url.includes("/output") ? groups : detail;
    return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", requests);
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => { closeReason(); root.unmount(); });
  host.remove();
  vi.unstubAllGlobals();
});

it("shows the source, the sum, the policies and what stays unresolved", async () => {
  await show();
  await until(() => expect(text()).toContain("TERM_Base_aggregate_output.csv"));
  expect(text()).toContain("Outgo less income.");
  expect(text()).toContain("12 policies in TERM_Base_output.csv; 1 without an amount");
  expect(text()).toContain("Other policies (11)");
  const rows = [...document.querySelectorAll("tr")].map((row) => row.textContent);
  expect(rows).toContain("Unresolved0"); // the rounding of the sum
  expect(rows.some((row) => row?.startsWith("Unresolved2.5"))).toBe(true); // the policies' real difference
  expect(text()).toContain('avk replicate "run.json" --policies 007');
  expect(text()).toContain("not written out");
});

it("keeps the total but lists nobody when policies are hidden", async () => {
  const hidden = { ...flow, replica: null, evidence: { ...flow.evidence, rows: [], other: null } };
  requests.mockImplementation(async (url: string) => new Response(JSON.stringify(url.includes("/trace") ? hidden : detail), { headers: { "Content-Type": "application/json" } }));
  await show();
  await until(() => expect(text()).toContain("They are not listed."));
  expect(text()).toContain("All policies");
  expect(text()).not.toContain("Other policies");
});

it("follows a column and comes back", async () => {
  await show();
  await until(() => expect(text()).toContain("Adds up from"));
  await press(/^Premiums$/i);
  await until(() => expect(text()).toContain("Other policies (11)"));
  expect(text()).toContain("009");
  await press(/^Back to/);
  await until(() => expect(text()).toContain("Adds up from"));
});

it("says why a trace was refused", async () => {
  requests.mockImplementation(async (url: string) => url.includes("/trace")
    ? new Response(JSON.stringify({ detail: "TERM has no output net_cashflows" }), { status: 422, headers: { "Content-Type": "application/json" } })
    : new Response(JSON.stringify(detail), { headers: { "Content-Type": "application/json" } }));
  await show();
  await until(() => expect(text()).toContain("AVK cannot trace this figure. TERM has no output net_cashflows"));
});

it("asks for a path before it traces a figure over several", async () => {
  await show(3);
  expect(requests.mock.calls.some(([url]) => String(url).includes("/trace"))).toBe(false);
  expect(text()).toContain("summarises 3 paths");
});

it("reads only rounding as zero", () => {
  expect(residual(1e-10, 5)).toBe(0);
  expect(residual(0.01, 5)).toBe(0.01);
  expect(residual(null, 5)).toBeNull();
});

it("names the run a figure came from", async () => {
  await show();
  await until(() => expect(text()).toContain("The run it came from"));
  expect(text()).toContain("Year end");
  expect(text()).toContain("run.json, with 1 change");
});

it("explains a change by its two figures and the policies behind it", async () => {
  await show();
  await act(async () => explain({ is: "change", label: "Change in premiums", from: { name: "Before", value: 100, target, figure: { is: "traced", target } }, to: { name: "After", value: 180, target: { ...target, run: "r2" }, figure: { is: "traced", target } } }));
  await until(() => expect(text()).toContain("Other policies (11)"));
  expect(text()).toContain("One figure less the other");
  expect(requests.mock.calls.map(([url]) => String(url)).find((url) => url.includes("/weights"))).toContain("other=r1");
});

it("says so when there is no trace, and shows the contract groups", async () => {
  await show();
  await act(async () => explain({ is: "written", run: "r1", label: "Service margin", measure: "CSM_CLOSING", value: 100, file: "groups.csv", where: "All groups", groups: true }));
  await until(() => expect(text()).toContain("AVK cannot trace this figure further"));
  await until(() => expect(text()).toContain("Contract groups that weigh most"));
  expect(text()).toContain("2025");
});
