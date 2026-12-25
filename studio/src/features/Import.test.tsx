import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ImportSession, Preview, Product, Question } from "@/api/onboarding";
import { useStudio } from "@/store/studio";
import { checksTie, ImportScreen, monthAfter, totalsRows } from "./Import";
import { distinctValues, settled } from "./ImportColumns";

const field = {
  source: "PREM", constant: null, absent: false, reason: "Known alias",
  unit: null, scale: null, confirmed: false, codes: {}, exclude: {}, modal_factors: {},
};
const product: Product = {
  product: "TERM", label: "Term",
  fields: [{ name: "Premium Amount", kind: "amount", meaning: "Annual premium", note: "", values: {} }],
};
const question: Question = {
  kind: "unit", field: "Premium Amount",
  reason: "The source header leaves the premium unit open.", suggested: null,
  options: [
    { value: "annual", label: "Full year", evidence: "One year of premium", suggested: null },
    { value: "instalment", label: "One instalment", evidence: "One payment", suggested: null },
  ],
};
const proposal: ImportSession = {
  id: "test-book", name: "legacy.csv",
  source: { rows: 2, blank_rows: 0, findings: [], columns: ["PREM"] },
  mapping: {
    name: "Legacy term", version: 1, product: "TERM", confirmed_by: "Reviewer",
    fields: { "Premium Amount": field }, unused: [], reader: {},
  },
  questions: [question],
};
const preview: Preview = {
  rows: { source: 2, written: 2, excluded: 0, rejected: 0, blank: 0 },
  totals: [{ field: "Premium Amount", unit: "annual", source: 1250.25, excluded: 0,
    rejected: 0, accepted: 1250.25, written: 1250.25, written_unit: "annual",
    unreadable_rows: 0, ties: true }],
  controls: [{ name: "rows", expected: 3, tolerance: 0, found: 2, difference: -1, ties: false }],
  rejections: [], exclusions: [], findings: [], questions: [], validation: [], examples: [],
};
const checked = {
  ...proposal, confirmed: true, questions: [], preview,
  check: { valuation_date: "2025-12-31", controls: [{ name: "rows", expected: 3, tolerance: 0 }] },
};

let root: Root;
let host: HTMLDivElement;
let cache: QueryClient;
const requests = vi.fn();

function respond(path: string, payload: Record<string, unknown> | ImportSession) {
  if (path === "/api/import/products") return { products: [product], unavailable: [] };
  if (path === "/api/import/sessions/test-book") return payload;
  if (path === "/api/import/bases?product=TERM") return { bases: [
    { workspace: "demo", name: "Term basis", file: "basis.json", products: ["TERM"], valuation_date: "2025-12-31", roll_forward: false }] };
  if (path.startsWith("/api/import/basis?")) return { items: [{
    name: "mortality_rates", category: "Mortality", meaning: "Review mortality", present: true,
    origin: "demonstration", file: "mortality.csv",
  }] };
  throw new Error("Unexpected request " + path);
}
function fetchMock(handler: (path: string, init?: RequestInit) => unknown) {
  requests.mockImplementation(async (url: string, init?: RequestInit) => {
    const result = handler(url, init);
    return new Response(JSON.stringify(result), { headers: { "Content-Type": "application/json" } });
  });
}
async function settle() {
  // React Query delivers subscriptions in scheduled notifications.
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
}
async function until(check: () => void) {
  for (let attempt = 0; attempt < 30; attempt++) {
    await settle();
    try { check(); return; } catch (error) { if (attempt === 29) throw error; }
  }
}
async function render() {
  await act(async () => root.render(<QueryClientProvider client={cache}><ImportScreen /></QueryClientProvider>));
}
function button(label: string) {
  const element = Array.from(host.querySelectorAll("button")).find((item) => item.textContent?.trim() === label);
  if (!element) throw new Error("Button missing: " + label);
  return element;
}
function select(label: string) {
  const element = Array.from(host.querySelectorAll("label")).find((item) => item.textContent?.startsWith(label))?.querySelector("select");
  if (!element) throw new Error("Select missing: " + label);
  return element;
}
async function click(element: HTMLElement) {
  await act(async () => element.click());
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  cache = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  localStorage.setItem("avk-studio-import", "test-book");
  vi.stubGlobal("fetch", requests);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  cache.clear();
  requests.mockReset();
  vi.unstubAllGlobals();
  localStorage.clear();
  history.replaceState(null, "", "/");
});

describe("Import policies", () => {
  const list = (label: string) => host.querySelector<HTMLSelectElement>(`select[aria-label="${label}"]`)!;
  async function pick(element: HTMLSelectElement, value: string) {
    await act(async () => { element.value = value; element.dispatchEvent(new Event("change", { bubbles: true })); });
  }

  it("asks for what the file does not say, then confirms every column with one press", async () => {
    const sent: [string, unknown][] = [];
    fetchMock((path, init) => {
      if (init?.method !== "POST") return respond(path, proposal);
      sent.push([path.split("/").pop()!, JSON.parse(String(init.body))]);
      return { ...proposal, questions: [], confirmed: path.endsWith("/confirm") };
    });
    await render();
    await until(() => expect(host.textContent).toContain("The marked line needs a choice from you."));
    const premium = list("The premium is for: premium amount");
    expect(premium.value).toBe("");
    await click(button("Use these columns"));
    expect(sent).toEqual([]);
    expect(host.textContent).toContain("Choose a value for premium amount.");
    expect(document.activeElement).toBe(premium);
    await pick(premium, "annual");
    await click(button("Use these columns"));
    await until(() => expect(host.textContent).toContain("Assumptions and date"));
    expect(sent).toEqual([
      ["answers", { answers: [{ field: "Premium Amount", changes: { unit: "annual", confirmed: true } }] }],
      ["confirm", { by: "Reviewer", name: "legacy" }],
    ]);
  });

  it("saves a column chosen with the arrow keys once, and goes on to the next field", async () => {
    const sent: unknown[] = [];
    const wide = { ...proposal, source: { ...proposal.source!, columns: ["PREM", "FEE", "NET"] } };
    fetchMock((path, init) => {
      if (init?.method !== "POST") return respond(path, wide);
      sent.push(JSON.parse(String(init.body)));
      return { ...wide, mapping: { ...wide.mapping!, fields: { "Premium Amount": { ...field, source: "NET" } } } };
    });
    await render();
    await until(() => expect(list("Column for premium amount")).not.toBeNull());
    const column = list("Column for premium amount");
    column.focus();
    await act(async () => { column.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })); });
    await pick(column, "FEE");
    await pick(column, "NET");
    expect(sent).toEqual([]);
    await act(async () => list("The premium is for: premium amount").focus());
    await until(() => expect(sent).toMatchObject([{ answers: [{ field: "Premium Amount", changes: { source: "NET" } }] }]));
    await until(() => expect(document.activeElement).toBe(list("The premium is for: premium amount")));
  });

  it("shows a question that an answer opened before anything is confirmed", async () => {
    const factors: Question = { ...question, kind: "modal_factors", options: [{ value: "12", label: "12", evidence: "", suggested: null }] };
    const paths: string[] = [];
    fetchMock((path, init) => {
      if (init?.method !== "POST") return respond(path, proposal);
      paths.push(path.split("/").pop()!);
      return { ...proposal, questions: [factors] };
    });
    await render();
    await until(() => expect(list("The premium is for: premium amount")).not.toBeNull());
    await pick(list("The premium is for: premium amount"), "instalment");
    await click(button("Use these columns"));
    await until(() => expect(host.textContent).toContain("Factor for 12 payments a year"));
    expect(paths).toEqual(["answers"]);
  });

  it("fills in suggestions and marks a guess, and leaves an unknown code open", () => {
    const smoking = { name: "Smoking Status", kind: "label", meaning: "Class", note: "", required: true,
      values: { NS: "Non-smoker", S: "Smoker", "Non-Smoker": "Non-smoker" } };
    const codes: Question = { kind: "codes", field: "Smoking Status", reason: "", suggested: null, options: [
      { value: "N", label: "N", evidence: "32 rows", suggested: "Non-Smoker" },
      { value: "X", label: "X", evidence: "2 rows", suggested: null },
    ] };
    const confirm: Question = { ...codes, kind: "confirm", options: [] };
    const open = { ...proposal, questions: [codes, confirm],
      mapping: { ...proposal.mapping!, fields: { "Smoking Status": { ...field, match: "likely" } } } };
    expect(settled(open, [smoking], {})).toEqual({ answers: [], missing: ["Smoking Status"] });
    expect(settled(open, [smoking], { "Smoking Status/codes/X": "exclude" }).missing).toEqual(["Smoking Status"]);
    expect(settled(open, [smoking], { "Smoking Status/codes/X": "S" })).toEqual({ missing: [], answers: [
      { field: "Smoking Status", changes: { codes: { N: "NS", X: "S" }, exclude: {}, confirmed: true } }] });
  });

  it("shows ties and blocks writing when a source control fails", async () => {
    fetchMock((path) => respond(path, checked));
    await render();
    await until(() => expect(host.textContent).toContain("2 read = 2 written + 0 left out + 0 rejected + 0 blank"));
    expect(host.textContent).toContain("1,250.25");
    expect(host.textContent).toContain("Ties");
    expect(host.textContent).toContain("Does not tie");
    expect(button("Value these policies").disabled).toBe(true);
    expect(button("Only save the policies").disabled).toBe(true);
  });

  it("takes the only assumptions there are, and values after the invented ones are accepted", async () => {
    const sent: string[] = [];
    fetchMock((path, init) => {
      if (init?.method === "POST" && path.startsWith("/api/import")) {
        sent.push(path.split("/").pop()!);
        if (path.endsWith("/write")) return { ...sound, written: { policy_file: "policies.parquet", fingerprint: "abc" } };
        expect(JSON.parse(String(init.body))).toEqual({ workspace: "demo", run_file: "basis.json", allow_demo_basis: true, allow_other_date: false });
        return { workspace: "imported", run_file: "valuation.json" };
      }
      return respond(path, sound);
    });
    const sound = { ...checked, preview: { ...preview, controls: [] }, check: { valuation_date: "2025-12-31", controls: [] } };
    await render();
    await until(() => expect(select("Assumptions").value).toBe("demo/basis.json"));
    await until(() => expect(host.textContent).toContain("I understand these are invented demonstration assumptions"));
    expect(host.textContent).toContain("Mortality rates");
    expect(button("Value these policies").disabled).toBe(true);
    const tick = host.querySelector<HTMLInputElement>("input[type=checkbox]")!;
    expect(tick.checked).toBe(false);
    await click(tick);
    await click(button("Value these policies"));
    // The stubbed server cannot start a run, so the run file opens for review.
    await until(() => expect(window.location.pathname).toBe("/setup"));
    expect(sent).toEqual(["write", "use"]);
    expect(useStudio.getState().workspace).toBe("imported");
    expect(useStudio.getState().runFile).toBe("valuation.json");
  });

  it("does not value at a date the assumptions are not for", async () => {
    fetchMock((path) => respond(path, { ...checked, preview: { ...preview, controls: [] }, check: { valuation_date: "2026-01-31", controls: [] } }));
    await render();
    await until(() => expect(host.textContent).toContain("These assumptions are for 31 Dec 2025"));
    expect(button("Value these policies").disabled).toBe(true);
  });

  it("goes on from last month: its assumptions, the next month end and the comparison", async () => {
    const used: unknown[] = [];
    fetchMock((path, init) => {
      if (path === "/api/workspaces") return { workspaces: [{ id: "december", name: "December list", origin: "import", folder: "", created: "", note: "" }] };
      if (path === "/api/runs") return { runs: [{ id: "r1", workspace: "december", status: "completed", run_type: "Valuation", valuation_date: "2025-12-31", products: ["TERM"], created: "2026-01-05" }] };
      if (path.endsWith("/use")) { used.push(JSON.parse(String(init?.body))); throw new Error("enough"); }
      return respond(path, { ...checked, follows: "december", written: { policy_file: "p", fingerprint: "f" }, preview: { ...preview, controls: [] }, check: { valuation_date: "2026-01-31", controls: [] } });
    });
    await render();
    await until(() => expect(host.querySelectorAll("input[type=checkbox]")).toHaveLength(2));
    expect(button("Value and compare with 31 Dec 2025").disabled).toBe(true);
    for (const box of host.querySelectorAll<HTMLInputElement>("input[type=checkbox]")) await click(box);
    await until(() => expect(button("Value and compare with 31 Dec 2025").disabled).toBe(false));
    await click(button("Value and compare with 31 Dec 2025"));
    await until(() => expect(used).toMatchObject([{ allow_other_date: true, allow_demo_basis: true }]));
    expect(["2025-12-31", "2026-01-31", "2026-02-28", "2026-03-15"].map(monthAfter)).toEqual(["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-15"]);
  });

  it("starts a new import when the last one is no longer there", async () => {
    localStorage.setItem("avk-studio-import", "test-book");
    requests.mockImplementation(async (url: string) => url === "/api/import/products"
      ? new Response(JSON.stringify({ products: [product], unavailable: [] }))
      : new Response(JSON.stringify({ detail: "No such import" }), { status: 404 }));
    await render();
    await until(() => expect(host.textContent).toContain("The last import is no longer here"));
    expect(host.textContent).toContain("Your list of policies");
    expect(host.querySelector('[role="alert"]')).toBeNull();
  });

  it("marks the finished steps and asks before the work is discarded", async () => {
    localStorage.setItem("avk-studio-import", "test-book");
    fetchMock((path) => respond(path, checked));
    await render();
    await until(() => expect(host.textContent).toContain("Value these policies"));
    expect(host.querySelectorAll('nav [aria-label="Done"]')).toHaveLength(2);
    await click(button("Start again"));
    await settle();
    expect(requests.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);
    expect(host.textContent).toContain("Value these policies");
  });

  it("sends one request when a form is submitted twice at once", async () => {
    localStorage.setItem("avk-studio-import", "test-book");
    fetchMock((path, init) => (init?.method === "POST" ? { ...proposal, questions: [], confirmed: true } : respond(path, { ...proposal, questions: [] })));
    await render();
    await until(() => expect(button("Use these columns").disabled).toBe(false));
    const form = button("Use these columns").closest("form")!;
    await act(async () => {
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    await settle();
    expect(requests.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
  });

  it("reports row and total reconciliation independently", () => {
    expect(distinctValues({ NS: "Non-smoker", S: "Smoker", "Non-Smoker": "Non-smoker" }))
      .toEqual([["NS", "Non-smoker"], ["S", "Smoker"]]);
    expect(totalsRows(preview.totals)[0].counts).toEqual([1250.25, 0, 0, 1250.25, 1250.25]);
    expect(checksTie(preview)).toBe(false);
    expect(checksTie({ ...preview, controls: [] })).toBe(true);
    expect(checksTie({ ...preview, controls: [], rows: { ...preview.rows, blank: 1 } })).toBe(false);
  });
});
