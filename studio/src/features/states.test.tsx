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
  it("asks about a book as soon as it is added", async () => {
    useStudio.setState({ workspace: "a" });
    await show(<HomeScreen />);
    await until(() => expect(button("Add another book: my own list, or a demo")).toBeDefined());
    await press("Add another book: my own list, or a demo");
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
