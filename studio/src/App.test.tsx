import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { navigate } from "./shell/router";
import { useAssistant } from "./store/assistant";
import { useConnection } from "./store/connection";
import { useStudio } from "./store/studio";

const BOOK = { id: "w1", name: "Demo Term", path: "demo", created: "2026-01-01T00:00:00" };
const run = (id: string) => ({ id, label: `Run ${id}`, workspace: "w1", run_file: "valuation.json", created: "2026-01-01T00:00:00", run_type: "Valuation", products: ["TERM"], valuation_date: "2025-12-31", status: "completed", files: [], notes: [], changes: 0 });
let routes: Record<string, unknown>;
let root: Root;
let client: QueryClient;

beforeEach(async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener: () => undefined, removeEventListener: () => undefined }));
  Element.prototype.scrollTo = () => undefined;
  localStorage.clear();
  window.history.replaceState(null, "", "/");
  routes = { "/api/workspaces": { workspaces: [] }, "/api/runs": { runs: [] }, "/api/workspaces/w1/runfiles": { run_files: [] }, "/api/catalog": { products: {} } };
  vi.stubGlobal("fetch", async (path: string) => {
    const found = routes[new URL(path, "http://studio").pathname];
    return new Response(JSON.stringify(found ?? { detail: "Not Found" }), { status: found ? 200 : 404 });
  });
  useConnection.setState({ state: "online", verified: Date.now() });
  useAssistant.getState().fresh();
  useStudio.setState({ workspace: null, runFile: null, openRun: null });
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  await act(async () => root.render(<QueryClientProvider client={client}><App /></QueryClientProvider>));
});
afterEach(() => {
  act(() => root.unmount());
  client.clear();
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

const until = (check: () => void) => vi.waitFor(async () => { await act(async () => undefined); check(); }, { timeout: 1500 });
const steps = () => document.querySelector('[aria-label="First steps"]')?.textContent ?? "";

describe("the page behind the assistant", () => {
  it("works on the book that the assistant made", async () => {
    await until(() => expect(document.body.textContent).toContain("No book yet"));
    routes["/api/workspaces"] = { workspaces: [BOOK] };
    act(() => useAssistant.setState({ items: [{ is: "tools", steps: [{ id: "t", label: "Making the demo book", status: "done", summary: "" }] }] }));
    await until(() => expect(useStudio.getState().workspace).toBe("w1"));
    expect(document.body.textContent).not.toContain("No book yet");
  });
});

describe("the list of screens", () => {
  const names = () => Array.from(document.querySelectorAll('nav[aria-label="Screens"] a')).map((a) => a.textContent);
  const press = (label: string) => act(async () => Array.from(document.querySelectorAll("nav button")).find((b) => b.textContent === label)!.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  it("starts short, keeps the open screen in it, and shows all of them on one press", async () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => undefined, removeEventListener: () => undefined }));
    await act(async () => root.render(null));
    await act(async () => root.render(<QueryClientProvider client={client}><App /></QueryClientProvider>));
    await until(() => expect(names()).toEqual(["Home", "Assumptions", "Import policies", "Results", "Compare"]));
    act(() => navigate("operations"));
    await until(() => expect(names()).toContain("Operations"));
    await press("All screens");
    expect(names().length).toBeGreaterThan(12);
    expect(localStorage.getItem("avk-studio-all-screens")).toBe("1");
    await press("Fewer screens");
    expect(names()).toHaveLength(6);
  });
});

describe("the first steps", () => {
  it("leave out whoever has worked here before", async () => {
    act(() => root.render(null));
    localStorage.clear();
    client.clear();
    routes["/api/runs"] = { runs: ["a", "b", "c"].map(run) };
    await act(async () => root.render(<QueryClientProvider client={client}><App /></QueryClientProvider>));
    await until(() => expect(localStorage.getItem("avk-studio-first-steps")).toBe("-1"));
    expect(steps()).toBe("");
  });
  it("follow what the person has done, and once closed never return", async () => {
    await until(() => expect(steps()).toContain("Value a demo book"));
    routes["/api/runs"] = { runs: [run("a")] };
    await act(() => client.invalidateQueries());
    await until(() => expect(steps()).toContain("go on where you left them"));
    act(() => navigate("policies"));
    expect(steps()).toBe("");
    act(() => navigate("home"));
    act(() => document.querySelector<HTMLButtonElement>('[aria-label="Close the first steps for good"]')!.click());
    routes["/api/runs"] = { runs: [] };
    await act(() => client.invalidateQueries());
    expect(steps()).toBe("");
    expect(localStorage.getItem("avk-studio-first-steps")).toBe("-1");
  });
});
