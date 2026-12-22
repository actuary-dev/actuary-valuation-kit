import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunMeta } from "@/api/types";
import { controlSummary, ReviewPackScreen, runOptions, splitFindings, type ControlTotal, type Finding, type PackDetail } from "./ReviewPack";

vi.mock("@/shell/router", () => ({ SCREENS: [], GROUPS: [], useScreen: () => "packs", navigate: () => {} }));

const run = (id: string, status = "completed") => ({
  id, label: "Term " + id, status, valuation_date: "2025-12-31", created: "2026-01-05T09:00:00+00:00",
}) as RunMeta;
const finding = (severity: Finding["severity"], message: string): Finding => ({ rule: "rule", severity, message, remedy: "Look again.", where: "results" });
const control = (name: string, status: ControlTotal["status"]): ControlTotal => ({
  name, status, expected: 1234.5, found: 1234.5, difference: 0, tolerance: 0, note: "",
});
const pack: PackDetail = {
  id: "20260105-090000-abcd", title: "Year end", created: "2026-01-05T09:00:00+00:00", digest: "ab".repeat(32),
  run_label: "Term b", reference_label: "Term a", attention: 2, open_decisions: 1,
  findings: [finding("info", "A note."), finding("review", "Currency is not recorded."), finding("blocker", "Policies do not tie.")],
  controls: [control("Policies read", "ties"), control("Policies written", "does not tie"), control("Policy file", "not available")],
  decisions: [{ id: "D01", question: "Are the results accepted?", why: "A second person checks.", role: "independent reviewer", finding: null, state: "open" }],
  files: {},
};

let root: Root;
let host: HTMLDivElement;
let cache: QueryClient;
const requests = vi.fn();

function serve(answers: Record<string, unknown>) {
  requests.mockImplementation(async (url: string, init?: RequestInit) => {
    const key = (init?.method ?? "GET") + " " + url;
    if (!(key in answers)) throw new Error("Unexpected request " + key);
    return new Response(JSON.stringify(answers[key]), { headers: { "Content-Type": "application/json" } });
  });
}
async function until(check: () => void) {
  for (let attempt = 0; attempt < 30; attempt++) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
    try { check(); return; } catch (error) { if (attempt === 29) throw error; }
  }
}
const render = () => act(async () => root.render(<QueryClientProvider client={cache}><ReviewPackScreen /></QueryClientProvider>));
function button(label: string) {
  const found = Array.from(host.querySelectorAll("button")).find((item) => item.textContent?.trim() === label);
  if (!found) throw new Error("Button missing: " + label);
  return found;
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.stubGlobal("fetch", requests);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  cache.clear();
  requests.mockReset();
  vi.unstubAllGlobals();
});

describe("Review pack", () => {
  it("needs a finished run, then shows what needs attention first and every decision open", async () => {
    serve({
      "GET /api/runs": { runs: [run("a"), run("b"), run("c", "running")] },
      "GET /api/packs/": { packs: [], damaged: ["20250101-000000-ffff"] },
      "POST /api/packs/": pack,
    });
    await render();
    await until(() => expect(host.textContent).toContain("Create a review pack"));
    expect(button("Create review pack").disabled).toBe(true);
    expect(host.textContent).toContain("never included");
    expect(host.textContent).not.toContain("Term c");
    await until(() => expect(host.textContent).toContain("1 pack cannot be read any more"));
    const select = host.querySelector("select")!;
    await act(async () => { select.value = "b"; select.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(button("Create review pack").disabled).toBe(false);
    await act(async () => button("Create review pack").click());
    await until(() => expect(host.textContent).toContain("2 points need attention."));
    const body = JSON.parse(String(requests.mock.calls.find(([, init]) => init?.method === "POST")![1].body));
    expect(body).toEqual({ run: "b", reference: null, title: "", prepared_by: "", include_basis: false });
    const text = host.textContent!;
    expect(text.indexOf("Policies do not tie.")).toBeLessThan(text.indexOf("Currency is not recorded."));
    expect(text).toContain("This pack records no approval.");
    expect(text).toContain("1 of 3 tie, 1 does not, 1 could not be checked");
    expect(Array.from(host.querySelectorAll("td")).filter((cell) => cell.textContent === "Open")).toHaveLength(1);
    const controls = Array.from(host.querySelectorAll("button")).map((item) => item.textContent?.toLowerCase() ?? "");
    expect(controls.filter((label) => /approve|accept|sign/.test(label))).toEqual([]);
  });

  it("offers completed runs only and never counts an unchecked control as tying", () => {
    expect(runOptions([run("a"), run("b"), run("c", "failed")], "a").map(([id]) => id)).toEqual(["b"]);
    expect(splitFindings(pack.findings).attention.map((item) => item.severity)).toEqual(["blocker", "review"]);
    expect(controlSummary([control("a", "ties")])).toBe("1 of 1 tie");
    expect(controlSummary([control("a", "not available")])).toBe("0 of 1 tie, 1 could not be checked");
  });
});
