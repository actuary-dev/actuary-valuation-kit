import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunMeta } from "@/api/types";
import { TopBar } from "@/shell/Shell";
import { useConnection } from "@/store/connection";
import { useSession } from "@/store/drafts";
import { emptyDraft, useStudio } from "@/store/studio";
import { TableEditor } from "@/components/TableEditor";
import { AssumptionsScreen } from "./Assumptions";
import { AuditScreen } from "./Audit";
import { CompareScreen } from "./Compare";
import { HomeScreen } from "./Home";
import { OperationsScreen } from "./Operations";
import { ResultsScreen } from "./Results";
import { ReviewPackScreen } from "./ReviewPack";
import { WorkspaceScreen } from "./Workspace";
import { SetupScreen } from "./Setup";
import { changeText, settingText } from "@/lib/reserveSettings";

// Each test drives one screen into a state that once had no way out or said the wrong thing.

type Reply = unknown | ((init: RequestInit | undefined, url: URL) => unknown);
let routes: Record<string, Reply>;
class Refusal {
  constructor(readonly status: number, readonly detail: string) {}
}
const refuse = (status: number, detail: string) => new Refusal(status, detail);

let host: HTMLDivElement;
let root: Root;
let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  localStorage.clear();
  sessionStorage.clear();
  routes = {
    "/api/health": { home: "C:/studio", version: "1.0", demo_products: ["TERM"] },
    "/api/catalog": { products: [] },
    "/api/workspaces": { workspaces: [{ id: "a", name: "Book a", folder: "C:/a", origin: "linked" }, { id: "b", name: "Book b", folder: "C:/b", origin: "linked" }] },
    "/api/workspaces/a/runfiles": { workspace: {}, run_files: [] },
    "/api/workspaces/b/runfiles": { workspace: {}, run_files: [] },
    "/api/runs": { runs: [] },
    "/api/scopes": { scope: null },
  };
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const url = new URL(path, "http://studio");
    const method = init?.method ?? "GET";
    const found = routes[`${method} ${url.pathname}`] ?? routes[url.pathname];
    const body = typeof found === "function" ? await found(init, url) : found ?? (url.pathname.endsWith("/log") ? { logs: [] } : undefined);
    if (body instanceof Refusal) return new Response(JSON.stringify({ detail: body.detail }), { status: body.status });
    return new Response(JSON.stringify(body ?? {}), { status: 200 });
  });
  useConnection.setState({ state: "online", verified: Date.now() });
  useSession.setState({ id: "one", ready: true, ended: null });
  useStudio.getState().forget();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});
afterEach(() => {
  act(() => root.unmount());
  client.clear();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const show = (node: ReactNode) =>
  act(async () => root.render(<QueryClientProvider client={client}><Tooltip.Provider>{node}</Tooltip.Provider></QueryClientProvider>));
const page = () => document.body.textContent ?? "";
const button = (label: string) => Array.from(document.querySelectorAll("button")).find((item) => item.textContent?.trim() === label);
const press = (label: string) => act(async () => button(label)!.click());
const until = (check: () => void) => vi.waitFor(async () => { await act(async () => undefined); check(); }, { timeout: 1200 });

const run = (id: string, change: Partial<RunMeta> = {}): RunMeta => ({
  id, label: `Run ${id}`, workspace: "a", run_file: "valuation.json", run_type: "Valuation", products: ["TERM"],
  valuation_date: "2025-12-31", status: "completed", stage: "completed", created: "2026-01-01T10:00:00+00:00", seconds: 2,
  changes: 0, notes: [], error: "", currency: null, digest: null, approved: {}, rerun_of: null, ...change,
} as unknown as RunMeta);
const detail = (meta: RunMeta) => ({ run: meta, drift: [], changes: [], setup: {}, run_file: {}, record: null, files: [], headline: [], audits: [] });

describe("reserve runs", () => {
  const settings = () => useStudio.getState().drafts["a::valuation.json"]?.settings ?? {};
  const assets = { Starting_Yield: 0.045, Asset_Term_Years: 10, Reinvestment_Spread: 0.01, Alternative_Spread: 0.009 };
  async function setup(product: string, declared = {}) {
    useStudio.setState({ workspace: "a", runFile: "valuation.json", saved: { "a::valuation.json": { state: "saved", revision: 1 } } });
    routes["/api/workspaces/a/describe"] = {
      declared: { Run_Type: "Valuation", Products_to_run: [product], Valuation_Date: "2026-12-31", ...declared },
      inputs: [], setting_files: ["curve.csv", "invented_exclusion.csv", "invented_scenarios.csv", "us_exclusion_scenarios.csv", "us_scenarios.csv"],
    };
    routes["/api/capabilities"] = { capabilities: [{ product: "US_TERM", run_mode: "SolvencyII", supported: false }] };
    await show(<SetupScreen />);
    await until(() => expect(button("Solvency II")).toBeDefined());
  }
  function enter(label: string, value: string) {
    const input = host.querySelector<HTMLInputElement | HTMLSelectElement>(`[aria-label="${label}"]:is(input,select)`)!;
    act(() => {
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value")!.set!.call(input, value);
      input.dispatchEvent(new Event(input instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
    });
  }
  function toggle(label: string) {
    const control = [...host.querySelectorAll<HTMLButtonElement>('button[role="switch"]')].find(b => b.closest("label")?.textContent === label)!;
    act(() => control.click());
  }
  function investments() {
    enter("Starting yield", "0.045");
    enter("Asset term (years)", "10");
    enter("Reinvestment spread", "0.01");
    enter("Alternative spread", "0.009");
  }
  // The two reserves.json files from demo generate, 50 policies with seed 209.
  it("writes the life demo and explains an unavailable type", async () => {
    await setup("US_TERM");
    await until(() => expect(button("Solvency II")!.disabled).toBe(true));
    expect(page()).toContain("Solvency II: not available for United States level term.");
    await press("United States statutory reserves");
    investments();
    enter("Test scenarios", "us_exclusion_scenarios.csv");
    enter("Stochastic scenarios", "us_scenarios.csv");
    expect(settings()).toEqual({ Run_Type: "USReserves", US_Reserves: { ...assets, Exclusion_Scenario_File: "us_exclusion_scenarios.csv", Scenario_File: "us_scenarios.csv" } });
    await press("Valuation");
    expect(settings()).toEqual({});
  });
  it("writes the annuity demo and removes the test inputs together", async () => {
    await setup("US_FIXED_ANNUITY");
    await press("United States annuity reserves");
    investments();
    enter("First principle-based issue date", "2026-01-01");
    enter("Stochastic scenarios", "invented_scenarios.csv");
    expect(page()).not.toContain("Exclusion limit");
    toggle("Apply the exclusion test");
    enter("Test scenarios", "invented_exclusion.csv");
    enter("Exclusion limit", "0.01");
    enter("Change in mortality improvement", "0.01");
    const base = { ...assets, Principle_Based_From: "2026-01-01", Scenario_File: "invented_scenarios.csv" };
    expect(settings()).toEqual({ Run_Type: "USAnnuityReserves", US_Annuity_Reserves: { ...base, Exclusion_Test: true,
      Exclusion_Scenario_File: "invented_exclusion.csv", Exclusion_Limit: 0.01, Improvement_Change: 0.01 } });
    toggle("Apply the exclusion test");
    expect(settings().US_Annuity_Reserves).toEqual(base);
    expect(page()).not.toContain("Change in mortality improvement");
  });
  it("shows the refused setting on the open card without the validation trace", async () => {
    const error = "run.json: invalid run configuration: 1 validation error for RunConfig\nUS_Annuity_Reserves\n  Value error, Set Exclusion_Limit between 0 and 0.06 [type=value_error, input_value={'Exclusion_Test': True}]";
    routes["/api/scopes"] = { scope: { state: "failed", stale: [], error } };
    await setup("US_INCOME_ANNUITY", { Run_Type: "USAnnuityReserves", US_Annuity_Reserves: { Exclusion_Test: true } });
    await until(() => expect(page()).toContain("Set Exclusion limit between 0 and 0.06"));
    expect(page()).not.toMatch(/Exclusion_|RunConfig|input_value/);
    expect(host.querySelector('[aria-label="Exclusion limit"]')!.closest("details")!.open).toBe(true);
    expect(settingText("Solvency_II.Capital.Past_Years.Premiums: Field required")).toContain("Last year’s gross premiums");
  });
  it("keeps the limit and scenarios while the single scenario test still needs them", async () => {
    await setup("US_INCOME_ANNUITY");
    await press("United States annuity reserves");
    toggle("United States income annuity");
    toggle("Apply the exclusion test");
    enter("Test scenarios", "invented_exclusion.csv");
    enter("Exclusion limit", "0.01");
    enter("Change in mortality improvement", "0.01");
    toggle("Apply the exclusion test");
    expect(settings().US_Annuity_Reserves).toEqual({
      Single_Scenario_Products: ["US_INCOME_ANNUITY"], Exclusion_Scenario_File: "invented_exclusion.csv", Exclusion_Limit: 0.01,
    });
    toggle("United States income annuity");
    expect(settings()).toEqual({ Run_Type: "USAnnuityReserves" });
  });
  it("removes the company declarations and amounts for a product taken out", async () => {
    const products = ["US_FIXED_ANNUITY", "US_INCOME_ANNUITY"];
    routes["/api/catalog"] = { products: products.map(code => ({ code, policy_table: "policies_" + code.toLowerCase(), family: "annuity", bases: [] })) };
    await setup(products[0], { Run_Type: "USAnnuityReserves", Products_to_run: products, US_Annuity_Reserves: {
      ...assets, Aggregate: true, Single_Scenario_Products: [products[1]], Exclusion_Limit: 0.01,
      Exclusion_Scenario_File: "invented_exclusion.csv", Interest_Maintenance_Reserve: { US_FIXED_ANNUITY: 10, US_INCOME_ANNUITY: 20 },
    } });
    await until(() => expect(host.querySelectorAll('input[type="checkbox"]')).toHaveLength(2));
    act(() => host.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')[1].click());
    expect(settings().US_Annuity_Reserves).toEqual({ ...assets, Interest_Maintenance_Reserve: { US_FIXED_ANNUITY: 10 } });
    expect(page()).not.toContain("Value both products together");
  });
  it("writes only the selected Solvency II blocks, including empty ones", async () => {
    await setup("TERM");
    await press("Solvency II");
    enter("Curve currency (three letters)", "inr");
    enter("Risk-free curve", "curve.csv");
    enter("Annual reinsurer default probability", "0");
    expect(page()).not.toContain("Prepare the balance sheet");
    toggle("Calculate capital requirements");
    toggle("Prepare the balance sheet");
    const basis = { Currency: "INR", Curve: { Path: "curve.csv" }, Reinsurer_Default_Probability: 0 };
    expect(settings()).toEqual({ Run_Type: "SolvencyII", Solvency_II: { ...basis, Capital: {}, Balance_Sheet: {} } });
    toggle("Calculate capital requirements");
    expect(settings().Solvency_II).toEqual(basis);
    expect(page()).not.toContain("Prepare the balance sheet");
  });
  it("takes riders out of the life risks only for riders, and forgets them with the block", async () => {
    routes["/api/catalog"] = { products: ["TERM", "DISABILITY_RIDER"].map(code => ({ code, made_from: code, policy_table: `policies_${code.toLowerCase()}`, companion_tables: [], optional_companion_tables: [], parameters: [], supported_shocks: [], tables: [], family: "protection", bases: [] })) };
    await setup("TERM", { Products_to_run: ["TERM", "DISABILITY_RIDER"] });
    await press("Solvency II");
    await until(() => expect(page()).toContain("Calculate capital requirements"));
    toggle("Calculate capital requirements");
    expect(page()).not.toContain("Mass accident ratio");
    toggle("Value riders as health business");
    enter("Mass accident ratio", "0.002");
    const named = [...host.querySelectorAll<HTMLButtonElement>('button[role="switch"]')].filter(b => /disability/i.test(b.closest("label")?.textContent ?? ""));
    act(() => named.at(-1)!.click());
    expect(settings().Solvency_II).toEqual({ Capital: { Health: { Mass_Accident_Ratio: 0.002, Products: ["DISABILITY_RIDER"] } } });
    expect(settingText("Solvency_II.Capital.Health.Mass_Accident_Ratio: Field required")).toContain("Mass accident ratio");
    toggle("Value riders as health business");
    expect(settings().Solvency_II).toEqual({ Capital: {} });
  });
  it("offers the paths for guarantees to universal life and to a product made from it", async () => {
    routes["/api/catalog"] = { products: [{ code: "MY_LIFE", made_from: "UNIVERSAL_LIFE", policy_table: "policies_my_life", companion_tables: [], optional_companion_tables: [], parameters: [], supported_shocks: [], tables: [], family: "savings", bases: [] }] };
    await setup("MY_LIFE");
    await press("Solvency II");
    await until(() => expect(page()).toContain("Value guarantees on many market paths"));
    toggle("Value guarantees on many market paths");
    enter("Number of paths", "100");
    expect(page()).toContain("Your own paths");
    enter("Annual interest rate volatility", "0.01");
    enter("Annual mean reversion", "0.05");
    enter("Seed", "7");
    expect(page()).not.toContain("Your own paths");
    expect(settings().Solvency_II).toEqual({ Guarantees: { Paths: 100, Interest_Volatility: 0.01, Mean_Reversion: 0.05, Seed: 7 } });
  });
  it.each(["UNIT_LINKED", "PARTICIPATING"])("asks for fund volatilities for %s", async code => {
    routes["/api/catalog"] = { products: [{ code, made_from: code, policy_table: `policies_${code.toLowerCase()}`, companion_tables: [], optional_companion_tables: [], parameters: [], supported_shocks: [], tables: [], family: "savings", bases: [] }] };
    await setup(code);
    await press("Solvency II");
    await until(() => expect(page()).toContain("Value guarantees on many market paths"));
    toggle("Value guarantees on many market paths");
    expect(page()).toContain("Volatility of interest rates and funds");
    expect(page()).toContain("Correlations");
    if (code === "PARTICIPATING") {
      enter("Participating share class", "ret_equity");
      expect(page()).toContain("Your own paths");
      expect(settings().Solvency_II).toEqual({ Guarantees: { Participating_Shares: "ret_equity" } });
    } else expect(page()).not.toContain("Participating share class");
    expect(page()).not.toContain("Annual interest rate volatility");
  });
  it("names each changed setting with its value", () => {
    const paths = { Guarantees: { Assets: "volatilities.csv" }, Capital: { Assets: "assets.csv" } };
    expect(changeText("Solvency_II", "", { Solvency_II: paths })).toContain("Volatility of interest rates and funds: volatilities.csv; Calculate capital requirements: on; Investments: assets.csv");
    const block = { Curve: { Path: "curve.csv" }, Capital: {}, Rule_Version: "from_2027" };
    expect(changeText("Solvency_II", "", { Solvency_II: block })).toBe("Risk-free curve: curve.csv; Calculate capital requirements: on; Rules to apply: Rules from 30 January 2027");
    expect(changeText("US_Reserves", "", { US_Reserves: { Starting_Assets: { US_TERM: 10 } } })).toBe("Starting assets, United States level term: 10");
    expect(changeText("US_Reserves", "", {})).toBe("Removed");
  });
  it("leaves an unchanged block out of the draft", async () => {
    await setup("US_TERM", { Run_Type: "USReserves", US_Reserves: { ...assets, Exclusion_Scenario_File: "us_exclusion_scenarios.csv" } });
    enter("Asset term (years)", "12");
    enter("Asset term (years)", "10");
    expect(settings()).toEqual({});
  });
  it.each(["USReserves", "USAnnuityReserves", "SolvencyII"])("opens %s on its main table", async run_type => {
    const meta = run("one", { run_type });
    const solvency = run_type === "SolvencyII";
    const main = solvency ? "solvency_ii_technical_provisions.csv" : "us_reserves.csv";
    routes["/api/runs"] = { runs: [meta] };
    routes["/api/runs/one"] = { ...detail(meta), files: [solvency ? "solvency_ii_balance_sheet.csv" : "US_TERM_reserve_by_policy.csv", main].map(path => ({ path, kind: "other", size: 100 })) };
    routes["/api/runs/one/output"] = (_: RequestInit | undefined, url: URL) => ({
      columns: ["Product", "Item", "Amount"], dtypes: { Product: "text", Item: "text", Amount: "float" }, total: 2,
      rows: [["All", url.searchParams.get("path") === main ? solvency ? "gross_best_estimate" : "MINIMUM_RESERVE" : "other", 5211886.204071545],
        ["All", solvency ? "scr_ratio" : "EXCLUSION_RATIO", solvency ? 1.978223766 : 0.014879512]],
    });
    await show(<ResultsScreen />);
    await until(() => expect(page()).toContain(solvency ? "Gross best estimate" : "Minimum reserve"));
    expect(page()).toContain(solvency ? "1.97822" : "0.0148795");
    expect(host.querySelector(".grid-table tbody td")?.textContent).toBe(solvency ? "Gross best estimate" : "Minimum reserve");
  });
});

describe("a run", () => {
  it("that has just started is shown before the list knows it", async () => {
    routes["/api/runs"] = { runs: [run("old")] };
    routes["/api/runs/old"] = detail(run("old"));
    routes["/api/runs/new"] = detail(run("new"));
    useStudio.setState({ workspace: "a", openRun: "new" });
    await show(<ResultsScreen />);
    await until(() => expect(host.querySelector("h1")?.textContent).toContain("Run new"));
  });

  it("of another workspace is not left open", async () => {
    routes["/api/runs"] = { runs: [run("a1"), run("b1", { workspace: "b" })] };
    routes["/api/runs/a1"] = detail(run("a1"));
    routes["/api/runs/b1"] = detail(run("b1", { workspace: "b" }));
    useStudio.setState({ workspace: "b", openRun: "a1" });
    await show(<ResultsScreen />);
    await until(() => expect(host.querySelector("h1")?.textContent).toContain("Run b1"));
  });

  it("that cannot be read says so and can be asked for again", async () => {
    routes["/api/runs"] = { runs: [run("a1")] };
    routes["/api/runs/a1"] = refuse(404, "No run a1");
    useStudio.setState({ workspace: "a", openRun: "a1" });
    await show(<ResultsScreen />);
    await until(() => expect(page()).toContain("No run a1"));
    routes["/api/runs/a1"] = detail(run("a1"));
    await press("Try again");
    await until(() => expect(host.querySelector("h1")?.textContent).toContain("Run a1"));
  });

  it("that was stopped says what is missing and what can be done", async () => {
    routes["/api/runs"] = { runs: [run("a1", { status: "stopped" })] };
    routes["/api/runs/a1"] = detail(run("a1", { status: "stopped" }));
    useStudio.setState({ workspace: "a", openRun: "a1" });
    await show(<ResultsScreen />);
    await until(() => expect(page()).toContain("This run was stopped before it finished"));
  });

  it("keeps its error on screen when stopping or deleting is refused", async () => {
    routes["/api/runs"] = { runs: [run("a1", { status: "running" })] };
    routes["/api/runs/a1"] = detail(run("a1", { status: "running", stage: "projecting" }));
    routes["POST /api/runs/a1/stop"] = refuse(500, "The worker did not stop");
    useStudio.setState({ workspace: "a", openRun: "a1" });
    await show(<ResultsScreen />);
    await until(() => expect(button("Stop")).toBeDefined());
    await press("Stop");
    await until(() => expect(page()).toContain("The worker did not stop"));
  });

  it("in two currencies names each of them", async () => {
    const products = ["TERM", "PARTICIPATING"];
    const meta = run("a1", { digest: "ab".repeat(32), products } as Partial<RunMeta>);
    routes["/api/runs"] = { runs: [meta] };
    const scope = { currency: null, currencies: { TERM: "GBP", PARTICIPATING: "INR" }, case_inputs: {} };
    routes["/api/runs/a1"] = { ...detail(meta), record: { scope } };
    useStudio.setState({ workspace: "a", openRun: "a1" });
    await show(<ResultsScreen />);
    await until(() => expect(page()).toContain("GBP (Term), INR (Participating)"));
    await press("Changes and provenance");
    await until(() => expect(page()).toContain("CurrencyGBP (Term), INR (Participating)"));
    expect(page()).not.toContain("amounts read as $");
  });

  it("shows what a moved slider does, and runs the whole book on one press", async () => {
    const values = (by: number) => ({ statistic: "single", measure: null, reason: null, file: "a.csv", product: "TERM", step: 1, scenarios: 1, values: { MCEV_BEL_BE: by } });
    const setup = { workspace: "a", run_file: "valuation.json", label: "", settings: { Projection_Term: 20 }, parameters: {}, tables: {}, files: {}, policies: null };
    const meta = run("one", { run_type: "Valuation", run_file: "valuation.json" });
    routes["/api/runs"] = { runs: [meta] };
    routes["/api/runs/one"] = { ...detail(meta), setup, headline: [{ ...values(100), case: "Base" }] };
    routes["/api/capabilities"] = { capabilities: [{ product: "TERM", run_mode: "Cases", basis: null, supported: true }], limits: {} };
    routes["/api/catalog"] = { products: [{ code: "TERM", label: "Term", outputs: [], supported_shocks: ["mortality", "interest"] }] };
    const asked: unknown[] = [];
    routes["POST /api/runs/one/estimate"] = (init: RequestInit) => {
      asked.push(JSON.parse(String(init.body)));
      return { headline: [{ ...values(10), case: "Base" }, { ...values(9), case: "x" }], policies: { TERM: [1000, 20000] } };
    };
    useStudio.setState({ workspace: "a", openRun: "one" });
    await show(<ResultsScreen />);
    await until(() => expect(document.querySelectorAll("input[type=range]")).toHaveLength(2));
    const slider = document.querySelector<HTMLInputElement>("input[type=range]")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(slider, "-20");
      slider.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(slider.getAttribute("aria-valuetext")).toBe("20% lower");
    await until(() => expect(page()).toContain("10.0% lowerEstimate"));
    expect(page()).toContain("from 1,000 of the 20,000 policies");
    const change = { Name: "Deaths 20 percent lower", Shocks: { mortality: { Multiplicative: 0.8 } } };
    expect(asked).toEqual([{ case: change }]);

    // The full run starts from the setup of this run, not from what is being edited now.
    let frozen: unknown;
    routes["POST /api/scopes"] = (init: RequestInit) => {
      frozen = JSON.parse(String(init.body));
      return refuse(422, "stop here");
    };
    await press("Run the whole book");
    await until(() => expect(page()).toContain("stop here"));
    expect(frozen).toEqual({ setup: { ...setup, label: "Deaths 20% lower", settings: { Projection_Term: 20, Cases: [change] } } });
  });

  it("says what it does not cover", async () => {
    routes["/api/runs"] = { runs: [run("one")] };
    routes["/api/runs/one"] = detail(run("one", { notes: ["One path only"] }));
    routes["/api/capabilities"] = { capabilities: [{ product: "TERM", run_mode: "IFRS17", basis: null, supported: null }, { product: "TERM", run_mode: "SolvencyII", basis: null, supported: false }], limits: { TERM: ["No currency conversion is performed."] } };
    useStudio.setState({ workspace: "a", openRun: "one", part: "cover" });
    Element.prototype.scrollIntoView = () => undefined;
    await show(<ResultsScreen />);
    await until(() => expect(document.activeElement?.textContent).toContain("No currency conversion is performed."));
    expect(document.activeElement?.textContent).toMatch(/run of its own: IFRS 17\..*One path only/);
    expect(document.activeElement?.textContent).not.toContain("Solvency II");
  });
  it("list is not called empty while it loads", async () => {
    routes["/api/runs"] = () => new Promise(() => undefined);
    await show(<ResultsScreen />);
    expect(page()).not.toContain("No runs yet");
    expect(page()).not.toContain("No run selected");
  });
});

describe("a demo book", () => {
  it("that fails to generate frees the dialog", async () => {
    routes["POST /api/workspaces/demo"] = { id: "job1", status: "queued" };
    routes["/api/jobs/job1"] = { id: "job1", status: "failed", message: "Not enough disk space" };
    await show(<WorkspaceScreen />);
    await press("New demo book");
    await press("Generate");
    await until(() => expect(page()).toContain("Not enough disk space"));
    expect(button("Generate")!.disabled).toBe(false);
    expect(button("Cancel")!.disabled).toBe(false);
  });

  it("whose job the studio no longer knows frees the dialog", async () => {
    routes["POST /api/workspaces/demo"] = { id: "job1", status: "queued" };
    routes["/api/jobs/job1"] = refuse(404, "job1");
    await show(<WorkspaceScreen />);
    await press("New demo book");
    await press("Generate");
    await until(() => expect(button("Generate")!.disabled).toBe(false));
  });
});

describe("the selection", () => {
  it("leaves a book that no longer exists for one that does", async () => {
    useStudio.setState({ workspace: "gone", runFile: "valuation.json", saved: { "gone::valuation.json": { revision: 0, state: "saved" } }, drafts: { "gone::valuation.json": emptyDraft() } });
    routes["/api/workspaces/gone/runfiles"] = refuse(404, "gone");
    routes["/api/workspaces/gone/describe"] = refuse(404, "gone");
    await show(<TopBar />);
    await until(() => expect(useStudio.getState().workspace).toBe("a"));
  });

  it("keeps its run file when the open workspace is chosen again", async () => {
    useStudio.setState({ workspace: "a", runFile: "cases.json" });
    await show(<WorkspaceScreen />);
    await until(() => expect(page()).toContain("Book a"));
    await act(async () => Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.includes("Book a"))!.click());
    expect(useStudio.getState().runFile).toBe("cases.json");
  });
});

describe("governed jobs", () => {
  const job = (id: string, state: string, change = {}) => ({ job_id: id, state, stage: null, tables: 0, done: !["queued", "running"].includes(state), text: `${state}`, fraction: 1, governance: [], scenarios: ["Base", "up"], products: ["TERM"], ...change });
  beforeEach(() => {
    routes["/api/operator/settings"] = { store: "C:/store", register: "C:/register", visibility: "masked", first_measure: "m1" };
    routes["/api/operator/jobs"] = { columns: ["Job", "State", "Submitted"], rows: [["other", "running", "2026-01-01"]] };
    routes["/api/operator/jobs/other"] = job("other", "running");
  });

  it("are shown as launched, never another job in their place", async () => {
    routes["POST /api/operator/jobs"] = { job_id: "mine", message: "Submitted" };
    routes["/api/operator/jobs/mine"] = job("mine", "queued");
    await show(<OperationsScreen />);
    await until(() => expect(button("Another run file")).toBeDefined());
    await press("Another run file");
    const file = host.querySelector<HTMLInputElement>('input[placeholder="The full path of the file"]')!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(file, "C:/books/run.json");
      file.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await press("Launch job");
    await until(() => expect(host.querySelector<HTMLSelectElement>('select[aria-label="Job"]')?.value).toBe("mine"));
  });

  it("that were cancelled do not look completed", async () => {
    routes["/api/operator/jobs"] = { columns: ["Job", "State", "Submitted"], rows: [["other", "cancelled", "2026-01-01"]] };
    routes["/api/operator/jobs/other"] = job("other", "cancelled");
    await show(<OperationsScreen />);
    await until(() => expect(button("Jobs")).toBeDefined());
    await press("Jobs");
    await until(() => expect(page()).toContain("Stopped"));
    expect(host.querySelector(".bg-pos")).toBeNull();
  });

  it("that cannot be read say so on Compare", async () => {
    routes["/api/operator/jobs/other"] = refuse(422, "The job folder is damaged");
    await show(<OperationsScreen />);
    await until(() => expect(button("Compare")).toBeDefined());
    await press("Compare");
    await until(() => expect(page()).toContain("The job folder is damaged"));
  });

  it("settings that cannot be read say so", async () => {
    routes["/api/operator/settings"] = refuse(500, "No settings");
    await show(<OperationsScreen />);
    await until(() => expect(page()).toContain("No settings"));
  });

  it("do not keep the validation of another file", async () => {
    routes["POST /api/operator/validate"] = { ok: true, lines: ["Inputs agree"], assumptions: [] };
    await show(<OperationsScreen />);
    await until(() => expect(button("Another run file")).toBeDefined());
    await press("Another run file");
    const file = host.querySelector<HTMLInputElement>('input[placeholder="The full path of the file"]')!;
    const type = (value: string) => act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(file, value);
      file.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await type("C:/books/run.json");
    await press("Validate");
    await until(() => expect(page()).toContain("Inputs agree"));
    await type("C:/books/other.json");
    await until(() => expect(page()).not.toContain("Inputs agree"));
  });
});

const typeIn = (label: string, value: string) =>
  act(async () => {
    const field = [...host.querySelectorAll("label")].find((l) => l.textContent?.startsWith(label))!.querySelector("input")!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });

describe("the operator", () => {
  let asked: string[];
  beforeEach(() => {
    asked = [];
    routes["/api/operator/settings"] = { store: "C:/store", register: "C:/register", visibility: "masked", first_measure: "m1" };
    routes["/api/operator/jobs"] = (_: unknown, url: URL) => {
      asked.push(url.searchParams.get("store")!);
      return { columns: ["Job", "State", "Submitted"], rows: [["one", "succeeded", "2026-01-01"]] };
    };
    routes["/api/operator/jobs/one"] = { job_id: "one", state: "succeeded", stage: null, tables: 1, done: true, text: "", fraction: 1, governance: [], scenarios: ["Base"], products: ["TERM"] };
    routes["/api/operator/measures"] = { measures: ["m1"], default: "m1" };
    routes["/api/operator/approvals"] = { columns: ["Decision"], rows: [] };
  });

  it("sees a trace only for the choices it was asked with", async () => {
    const facts = { Units: "$", Kind: "flow", Sign: null, Owner: "Cashflows", Aggregation: null };
    routes["POST /api/operator/trace"] = {
      trace: { side: { scenario: "Base" }, product: "TERM", measure: "CASHFLOWS_PREMIUM_BE", step: 1, value: 42, dictionary: facts, expression: "premium_pp@be * lives_begin@be", description: "Premiums received", dependencies: ["premium_pp@be"], tables: { mortality: "ab12" }, policy_count: 2, reproduced: 42, notes: [] },
      policies: null,
    };
    await show(<OperationsScreen />);
    await until(() => expect(button("Trace")).toBeDefined());
    await press("Trace");
    await until(() => expect(host.querySelectorAll("button").length).toBeGreaterThan(0));
    await until(() => expect(page()).toContain("Policy number"));
    const trace = [...host.querySelectorAll("button")].filter((b) => b.textContent === "Trace").at(-1)!;
    await act(async () => trace.click());
    await until(() => expect(page()).toContain("Term, Base, at the valuation date"));
    expect(page()).toContain("The 2 policy values add up to 42");
    await typeIn("Policy number", "7");
    expect(page()).not.toContain("Term, Base, at the valuation date");
    expect(page()).toContain("have changed since the last trace");
  });

  const traced = async (change: object) => {
    const facts = { Units: "$ per policy", Kind: "flow", Sign: null, Owner: "Cashflows", Aggregation: null };
    routes["POST /api/operator/trace"] = {
      trace: { side: { scenario: "Base" }, product: "TERM", measure: "CASHFLOWS_PREMIUM_BE", step: 1, value: 1000, dictionary: facts, expression: null, description: null, dependencies: [], tables: {}, currency: null, policy_count: 5, policies_missing: 0, reproduced: 1000, notes: [], ...change },
      policies: null,
    };
    await show(<OperationsScreen />);
    await until(() => expect(button("Trace")).toBeDefined());
    await press("Trace");
    await until(() => expect(page()).toContain("Policy number"));
    await act(async () => [...host.querySelectorAll("button")].filter((b) => b.textContent === "Trace").at(-1)!.click());
    await until(() => expect(page()).toContain("Term, Base, at the valuation date"));
  };
  const ticked = () => host.querySelector(".lucide-circle-check, .lucide-check-circle-2, .lucide-circle-check-big") !== null;

  it("reads a traced amount in the currency the job recorded", async () => {
    await traced({ currency: "INR", reproduced: 1000 + 1e-9 });
    expect(page()).toContain("In INR per policy");
    expect(page()).toContain("The 5 policy values add up to 1,000");
    expect(page()).not.toContain("Unresolved");
    expect(ticked()).toBe(true);
  });

  it("sees what the policies leave over, and how many have no value", async () => {
    await traced({ reproduced: 900, policies_missing: 2 });
    expect(page()).toContain("In $ per policy");
    expect(page()).toContain("Unresolved: 100");
    expect(page()).toContain("2 policies have no value and are not in the sum");
    expect(ticked()).toBe(false);
  });

  it("is given no percentage for a change that is missing", async () => {
    routes["/api/operator/jobs/one"] = { job_id: "one", state: "succeeded", stage: null, tables: 1, done: true, text: "", fraction: 1, governance: [], scenarios: ["Base", "up"], products: ["TERM"] };
    const compared = (change: number | null) => ({ lines: [], stale: false, headline: { measure: "CASHFLOWS_PREMIUM_BE", base: 100, shock: 250, change }, table: { columns: ["Measure"], rows: [] } });
    routes["POST /api/operator/compare"] = compared(null);
    await show(<OperationsScreen />);
    await until(() => expect(button("Compare")).toBeDefined());
    await press("Compare");
    await until(() => expect(page()).toContain("Shock250.00"));
    expect(page()).toMatch(/Changen\/a(?!–|\d)/);
  });

  it("cannot record the same approval twice by pressing again", async () => {
    routes["POST /api/operator/approvals"] = { decision_id: "D1", message: "D1: approved" };
    await show(<OperationsScreen />);
    await until(() => expect(button("Approvals")).toBeDefined());
    await press("Approvals");
    await typeIn("Run file", "C:/books/run.json");
    await typeIn("Approver", "A");
    await press("Approve");
    await until(() => expect(page()).toContain("D1: approved"));
    expect(button("Approve")!.disabled).toBe(true);
  });

  it("types a job store without each letter being read as one", async () => {
    await show(<OperationsScreen />);
    await until(() => expect(asked).toEqual(["C:/store"]));
    await typeIn("Job store", "C:/s");
    await typeIn("Job store", "C:/shared");
    expect(asked).toEqual(["C:/store"]);
    await act(async () => {
      [...host.querySelectorAll("label")].find((l) => l.textContent?.startsWith("Job store"))!.querySelector("input")!.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    await until(() => expect(asked).toEqual(["C:/store", "C:/shared"]));
  });
});

describe("an audit workbook", () => {
  const book = (status: string, change = {}) => ({ id: "w1", status, file: "audit/w1.xlsx", created: "2026-01-01T10:00:00", note: "", request: { policies: [], first: 5, case: null, basis: null }, result: null, error: "", ...change });

  it("is not said to need a run while the runs load", async () => {
    routes["/api/runs"] = () => new Promise(() => undefined);
    await show(<AuditScreen />);
    expect(page()).not.toContain("No completed run");
    expect(page()).not.toContain("Run first");
  });

  it("says why its run cannot be read", async () => {
    routes["/api/runs"] = { runs: [run("a1")] };
    routes["/api/runs/a1"] = refuse(500, "The run folder is damaged");
    await show(<AuditScreen />);
    await until(() => expect(page()).toContain("The run folder is damaged"));
  });

  it("that was interrupted says that there is no file", async () => {
    routes["/api/runs"] = { runs: [run("a1")] };
    routes["/api/runs/a1"] = { ...detail(run("a1")), audits: [book("interrupted")] };
    await show(<AuditScreen />);
    await until(() => expect(page()).toContain("Interrupted"));
    expect(page()).toContain("Generate it again");
  });

  it("of a stress run names no case, and one policy is enough", async () => {
    const sent: unknown[] = [];
    routes["/api/runs"] = { runs: [run("a1", { run_type: "StressCapital" })] };
    routes["/api/runs/a1"] = { ...detail(run("a1", { run_type: "StressCapital" })), files: [{ path: "TERM_StressCapital_seriatim_output.csv", kind: "seriatim", product: "TERM", case: "StressCapital" }] };
    routes["/api/runs/a1/output"] = { columns: ["Policy_Number"], all_columns: ["Policy_Number"], dtypes: { Policy_Number: "text" }, total: 3, offset: 0, rows: [["P1"], ["P2"], ["P3"]] };
    routes["POST /api/runs/a1/audit"] = (init: RequestInit | undefined) => (sent.push(JSON.parse(String(init?.body))), book("running"));
    useStudio.setState({ auditPolicy: "P2" });
    await show(<AuditScreen />);
    await until(() => expect(page()).toContain("P2."));
    await press("Make the workbook");
    await until(() => expect(sent).toMatchObject([{ case: null, policies: ["P2"] }]));
  });
});

describe("a review pack", () => {
  const pack = { id: "p1", title: "Pack one", created: "2026-01-01T10:00:00Z", digest: "abc", products: ["TERM"], run_label: "Base", reference_label: null, attention: 0, open_decisions: 0 };
  const full = { ...pack, findings: [], controls: [], decisions: [], files: {}, corrections: [] };
  beforeEach(() => {
    routes["/api/runs"] = { runs: [run("a1")] };
    routes["/api/packs/"] = { packs: [pack], damaged: [], waiting: [] };
    routes["/api/packs/p1"] = full;
  });
  const open = async () => {
    await show(<ReviewPackScreen />);
    await until(() => expect(button("Pack one")).toBeDefined());
    await press("Pack one");
  };

  it("says when its fingerprint could not be copied", async () => {
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: () => Promise.reject(new Error("denied")) } });
    await open();
    await until(() => expect(button("Copy")).toBeDefined());
    await press("Copy");
    await until(() => expect(page()).toContain("could not be copied"));
  });

  it("that cannot be opened can be asked for again", async () => {
    routes["/api/packs/p1"] = refuse(500, "The pack is locked");
    await open();
    await until(() => expect(page()).toContain("The pack is locked"));
    expect(button("Try again")).toBeDefined();
  });
});

describe("a comparison", () => {
  it("with a run that is gone says so", async () => {
    routes["/api/runs"] = { runs: [run("a1")] };
    routes["/api/runs/a1"] = detail(run("a1"));
    routes["/api/runs/old"] = refuse(404, "No run old");
    useStudio.setState({ compare: ["old", "a1"] });
    await show(<CompareScreen />);
    await until(() => expect(page()).toContain("No run old"));
  });
});

describe("a pasted table", () => {
  it("without a header row is refused in the dialog, which stays open", async () => {
    const changed = vi.fn();
    await show(<TableEditor name="lapse" columns={["Year", "Rate"]} dtypes={{ Year: "int", Rate: "float" }} base={[[1, 0.1]]} rows={[[1, 0.1]]} onChange={changed} />);
    await press("Paste or upload CSV");
    await press("Replace the table");
    expect(page()).toContain("no header row");
    expect(changed).not.toHaveBeenCalled();
  });
});

describe("the screens under Prepare", () => {
  it("say why the run file cannot be read", async () => {
    routes["/api/workspaces/a/describe"] = refuse(422, "valuation.json is not valid JSON");
    useStudio.setState({ workspace: "a", runFile: "valuation.json", saved: { "a::valuation.json": { state: "saved", revision: 1 } } });
    await show(<AssumptionsScreen />);
    await until(() => expect(page()).toContain("valuation.json is not valid JSON"));
  });
});

describe("the first page", () => {
  it("leads to ten tasks, and says what one of them waits for", async () => {
    routes["/api/workspaces/a/runfiles"] = { workspace: {}, run_files: [{ file: "valuation.json", run_type: "Valuation", products: ["TERM"], valuation_date: "2025-12-31" }] };
    routes["/api/runs"] = { runs: [run("one")] };
    useStudio.setState({ workspace: "a", runFile: "valuation.json" });
    await show(<HomeScreen />);
    await until(() => expect(page()).toContain("See what a run does not cover"));
    const rows = Array.from(document.querySelectorAll<HTMLButtonElement>("section[aria-label] li button")).filter((b) => b.closest("section")!.getAttribute("aria-label") !== "Recent runs");
    expect(rows).toHaveLength(10);
    expect(rows.filter((b) => b.disabled).map((b) => b.textContent)).toEqual([expect.stringContaining("no case to try"), expect.stringContaining("After you try a case"), expect.stringContaining("After your second run")]);
    await act(async () => rows.find((b) => b.textContent?.startsWith("See what a run does not cover"))!.click());
    expect(useStudio.getState()).toMatchObject({ openRun: "one", part: "cover" });
  });

  it("asks about a book as soon as it is added", async () => {
    useStudio.setState({ workspace: "a" });
    await show(<HomeScreen />);
    await until(() => expect(button("Add another book")).toBeDefined());
    await press("Add another book");
    expect(page()).toContain("Try the demo");
    await act(async () => useStudio.setState({ workspace: "b" }));
    await until(() => expect(page()).toContain("About Book b"));
    expect(page()).not.toContain("Try the demo");
  });

  it("does not judge a question that is still being typed", async () => {
    routes["/api/assistant/status"] = { available: false };
    useStudio.setState({ workspace: "a" });
    await show(<HomeScreen />);
    await until(() => expect(document.querySelector("textarea")).toBeTruthy());
    const box = document.querySelector("textarea")!;
    const type = (text: string) => act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(box, text);
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    const said = "That was not understood";
    await type("What if deaths");
    expect(page()).not.toContain(said);
    await act(async () => box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    expect(page()).toContain(said);
    await type("What if deaths go");
    expect(page()).not.toContain(said);
    await vi.waitFor(async () => { await act(async () => undefined); expect(page()).toContain(said); }, { timeout: 3000 });
  });
});
