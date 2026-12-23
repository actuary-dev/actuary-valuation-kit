import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ImportSession, Preview, Product, Question } from "@/api/onboarding";
import { useStudio } from "@/store/studio";
import {
  checksTie, distinctValues, ImportScreen, matchingState, orderQuestions, splitQuestions, totalsRows,
} from "./Import";

const field = {
  source: "PREM", constant: null, absent: false, reason: "Known alias",
  unit: null, scale: null, confirmed: false, codes: {}, exclude: {}, modal_factors: {},
};
const product: Product = {
  product: "TERM", label: "Term",
  fields: [{ name: "Premium Amount", kind: "amount", meaning: "Annual premium", note: "", values: {} }],
};
const question: Question = {
  kind: "unit", field: "Premium Amount", prompt: "Is PREM annual or one instalment?",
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
async function choose(label: string, value: string) {
  const element = select(label);
  await act(async () => {
    element.value = value;
    element.dispatchEvent(new Event("change", { bubbles: true }));
  });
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
  it("requires an explicit answer before confirming the column matching", async () => {
    fetchMock((path, init) => {
      if (path.endsWith("/answers")) {
        expect(JSON.parse(String(init?.body))).toEqual({
          answers: [{ field: "Premium Amount", changes: { unit: "annual", confirmed: true } }],
        });
        return { ...proposal, questions: [] };
      }
      return respond(path, proposal);
    });
    await render();
    await until(() => expect(host.textContent).toContain(question.prompt));
    expect(host.textContent).toContain("One year of premium");
    expect(host.textContent).toContain("One payment");
    const radios = Array.from(host.querySelectorAll<HTMLInputElement>("input[type=radio]"));
    expect(radios).toHaveLength(2);
    expect(radios.every((radio) => !radio.checked)).toBe(true);
    expect(button("Apply answer").disabled).toBe(true);
    expect(button("Confirm column matching").disabled).toBe(true);
    await click(radios[0]);
    expect(button("Apply answer").disabled).toBe(false);
    await click(button("Apply answer"));
    await until(() => expect(button("Confirm column matching").disabled).toBe(false));
  });

  it("confirms the plain matches together and every code of a column together", async () => {
    const codes: Question = {
      kind: "codes", field: "Smoking Status", prompt: "What does each code in SMK mean?", reason: "", suggested: null,
      options: [
        { value: "N", label: "N", evidence: "32 rows", suggested: "NS" },
        { value: "X", label: "X", evidence: "2 rows", suggested: null },
      ],
    };
    const confirmation = (name: string): Question => ({ ...question, kind: "confirm", field: name, options: [] });
    const smoking = { name: "Smoking Status", kind: "label", meaning: "Class", note: "",
      values: { NS: "Non-smoker", S: "Smoker", "Non-Smoker": "Non-smoker" } };
    const sent: unknown[] = [];
    const open = { ...proposal,
      questions: [codes, confirmation("Smoking Status"), confirmation("Gender"), confirmation("Policy Number")],
      mapping: { ...proposal.mapping!, fields: Object.fromEntries(
        ["Smoking Status", "Gender", "Policy Number"].map((name) => [name, field])) } };
    fetchMock((path, init) => {
      if (path === "/api/import/products") return { products: [{ ...product, fields: [smoking] }], unavailable: [] };
      if (path.endsWith("/answers")) {
        sent.push(JSON.parse(String(init?.body)));
        return sent.length === 1 ? { ...open, questions: [codes] } : { ...open, questions: [] };
      }
      return respond(path, open);
    });
    await render();
    await until(() => expect(host.textContent).toContain("3 of 3 inputs have a column. 2 questions left."));
    await click(button("Confirm all 2 matches"));
    await until(() => expect(host.textContent).toContain("1 question left."));
    expect(sent[0]).toEqual({ answers: ["Gender", "Policy Number"].map((name) => (
      { field: name, changes: { confirmed: true } })) });
    const decision = (code: string) => host.querySelector<HTMLSelectElement>(`select[aria-label="Decision for ${code}"]`)!;
    expect([decision("N").value, decision("X").value]).toEqual(["", ""]);
    await click(button("Fill in the suggestion"));
    expect(decision("N").value).toBe("NS");
    expect(button("Apply these 2 decisions").disabled).toBe(true);
    await act(async () => {
      decision("X").value = "S";
      decision("X").dispatchEvent(new Event("change", { bubbles: true }));
    });
    await click(button("Apply these 2 decisions"));
    await until(() => expect(host.textContent).toContain("Every question is answered."));
    expect(sent[1]).toEqual({ answers: [{ field: "Smoking Status",
      changes: { codes: { N: "NS", X: "S" }, exclude: {}, confirmed: true } }] });
  });

  it("shows ties and blocks writing when a source control fails", async () => {
    fetchMock((path) => respond(path, checked));
    await render();
    await until(() => expect(host.textContent).toContain("2 read = 2 written + 0 left out + 0 rejected + 0 blank"));
    expect(host.textContent).toContain("1,250.25");
    expect(host.textContent).toContain("Ties");
    expect(host.textContent).toContain("Does not tie");
    expect(button("Write the policy book").disabled).toBe(true);
  });

  it("names demonstration tables and requires explicit acceptance before creating the run", async () => {
    fetchMock((path, init) => {
      if (path === "/api/workspaces") return { workspaces: [{ id: "demo", name: "Term basis" }] };
      if (path === "/api/workspaces/demo/runfiles") return { run_files: [{ file: "basis.json" }] };
      if (path.startsWith("/api/import/basis?")) return { items: [{
        name: "mortality_rates", category: "Mortality", meaning: "Review mortality", present: true,
        origin: "demonstration", file: "mortality.csv",
      }] };
      if (path.endsWith("/use")) {
        expect(JSON.parse(String(init?.body))).toEqual({
          workspace: "demo", run_file: "basis.json", allow_demo_basis: true,
        });
        return { workspace: "imported", run_file: "valuation.json" };
      }
      return respond(path, { ...checked, written: { policy_file: "policies.parquet", fingerprint: "abc" } });
    });
    await render();
    await until(() => expect(select("Basis workspace").textContent).toContain("Term basis"));
    await choose("Basis workspace", "demo");
    await until(() => expect(select("Basis run file").textContent).toContain("basis.json"));
    await choose("Basis run file", "basis.json");
    await until(() => expect(host.textContent).toContain("mortality_rates"));
    expect(host.textContent).toContain("I understand these are invented demonstration assumptions");
    expect(button("Create the run").disabled).toBe(true);
    const tick = host.querySelector<HTMLInputElement>("input[type=checkbox]")!;
    expect(tick.checked).toBe(false);
    await click(tick);
    expect(button("Create the run").disabled).toBe(false);
    await click(button("Create the run"));
    await until(() => expect(useStudio.getState().workspace).toBe("imported"));
    expect(useStudio.getState().runFile).toBe("valuation.json");
    expect(window.location.pathname).toBe("/setup");
  });

  it("starts a new import when the last one is no longer there", async () => {
    localStorage.setItem("avk-studio-import", "test-book");
    requests.mockImplementation(async (url: string) => url === "/api/import/products"
      ? new Response(JSON.stringify({ products: [product], unavailable: [] }))
      : new Response(JSON.stringify({ detail: "No such import" }), { status: 404 }));
    await render();
    await until(() => expect(host.textContent).toContain("The last import is no longer here"));
    expect(host.textContent).toContain("Choose the policy extract");
    expect(host.querySelector('[role="alert"]')).toBeNull();
  });

  it("marks the finished steps and asks before the work is discarded", async () => {
    localStorage.setItem("avk-studio-import", "test-book");
    fetchMock((path) => respond(path, checked));
    await render();
    await until(() => expect(host.textContent).toContain("Write the policy book"));
    expect(host.querySelectorAll('nav [aria-label="Done"]')).toHaveLength(2);
    await click(button("Start again"));
    await settle();
    expect(requests.mock.calls.some(([, init]) => init?.method === "DELETE")).toBe(false);
    expect(host.textContent).toContain("Write the policy book");
  });

  it("sends one request when a form is submitted twice at once", async () => {
    localStorage.setItem("avk-studio-import", "test-book");
    fetchMock((path, init) => (init?.method === "POST" ? { ...proposal, questions: [], confirmed: true } : respond(path, { ...proposal, questions: [] })));
    await render();
    await until(() => expect(button("Confirm column matching").disabled).toBe(false));
    const form = button("Confirm column matching").closest("form")!;
    await act(async () => {
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
      form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    await settle();
    expect(requests.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
  });

  it("orders decisions and reports row and total reconciliation independently", () => {
    const confirmation: Question = { ...question, kind: "confirm" };
    expect(orderQuestions([confirmation, question])).toEqual([question, confirmation]);
    expect(splitQuestions([confirmation, question])).toEqual({ matches: [], single: [question] });
    expect(splitQuestions([confirmation])).toEqual({ matches: [confirmation], single: [] });
    expect(distinctValues({ NS: "Non-smoker", S: "Smoker", "Non-Smoker": "Non-smoker" }))
      .toEqual([["NS", "Non-smoker"], ["S", "Smoker"]]);
    expect(matchingState(field, true)).toBe("Needs an answer");
    expect(matchingState({ ...field, confirmed: true }, false)).toBe("Matched");
    expect(totalsRows(preview.totals)[0].counts).toEqual([1250.25, 0, 0, 1250.25, 1250.25]);
    expect(checksTie(preview)).toBe(false);
    expect(checksTie({ ...preview, controls: [] })).toBe(true);
    expect(checksTie({ ...preview, controls: [], rows: { ...preview.rows, blank: 1 } })).toBe(false);
  });
});
