import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConfirmHost } from "@/components/confirm";
import { AiSettingsScreen } from "@/features/AiSettings";
import { BuildsScreen } from "@/features/Builds";
import { useAssistant } from "@/store/assistant";
import { useConnection } from "@/store/connection";
import { AssistantPanel } from "./Panel";

// The three screens that need the assistant, with it and without it.

let routes: Record<string, unknown>;
let sent: { call: string; body: unknown }[];
let host: HTMLDivElement;
let root: Root;
let client: QueryClient;

const STATUS = { available: true, provider: { id: "local", label: "On this computer", model: "small-model" }, builder: { available: true, reason: null } };
const BUILD = { build_id: "b1", title: "Decreasing term", brief: "Falls to zero", stage: "ready", enabled: false, files: [{ path: "term/product.py", added: 84, removed: 0 }], checks: [{ name: "Hand calculation", status: "passed", detail: "12 of 12 agree" }], report_md: "The sum assured **falls**." };

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  Element.prototype.scrollIntoView = () => undefined; // jsdom has no layout
  sent = [];
  routes = {
    "/api/assistant/status": STATUS,
    "/api/assistant/threads": [],
    "/api/assistant/providers": [{ id: "cloud", label: "A service", kind: "openai_compatible", base_url: "https://service.example/v1", models: [{ id: "m1", label: "Model 1", tools: true, free: true }], needs_key: true, configured: false, help_url: null }],
    "/api/assistant/builds": [BUILD],
    "/api/assistant/builds/b1": BUILD,
  };
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const url = new URL(path, "http://studio").pathname;
    if (method !== "GET") sent.push({ call: `${method} ${url}`, body: init?.body ? JSON.parse(String(init.body)) : null });
    const found = routes[`${method} ${url}`] ?? (method === "GET" ? routes[url] : {});
    if (found instanceof ReadableStream) return new Response(found, { status: 200, headers: { "Content-Type": "text/event-stream" } });
    if (typeof found === "string") return new Response(found);
    return new Response(JSON.stringify(found ?? { detail: "Not Found" }), { status: found === undefined ? 404 : 200 });
  });
  useConnection.setState({ state: "online", verified: Date.now() });
  useAssistant.getState().fresh();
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

const show = (node: ReactNode) => act(async () => root.render(<QueryClientProvider client={client}><Tooltip.Provider>{node}</Tooltip.Provider></QueryClientProvider>));
const page = () => document.body.textContent ?? "";
const button = (label: string | RegExp) => [...document.querySelectorAll("button")].find((b) => (typeof label === "string" ? b.textContent?.trim() === label : label.test(b.textContent ?? "")));
const press = (label: string | RegExp) => act(async () => button(label)!.click());
const until = (check: () => void) => vi.waitFor(async () => { await act(async () => undefined); check(); }, { timeout: 1500 });
const fill = (field: HTMLInputElement | HTMLTextAreaElement, text: string) => act(async () => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")!.set!.call(field, text);
  field.dispatchEvent(new Event("input", { bubbles: true }));
});

describe("without the assistant", () => {
  beforeEach(() => { delete routes["/api/assistant/status"]; });
  it("every screen says how to switch it on", async () => {
    await show(<><AssistantPanel docked /><AiSettingsScreen /></>);
    await until(() => expect(page().match(/avk-agents serve/g)?.length).toBeGreaterThanOrEqual(2));
  });
  it("new products points to the settings", async () => {
    await show(<BuildsScreen />);
    await until(() => expect(button("Open AI settings")).toBeDefined());
    expect(button("Build it")).toBeUndefined();
  });
});

describe("new products", () => {
  it("lets a checked product be used", async () => {
    await show(<BuildsScreen />);
    await until(() => expect(button(/^Decreasing term/)).toBeDefined());
    await press(/^Decreasing term/);
    await until(() => expect(page()).toContain("12 of 12 agree"));
    await press("Use this product");
    expect(sent).toEqual([{ call: "POST /api/assistant/builds/b1/enable", body: {} }]);
  });
  it("lets one be used whose second calculation differs, and its label says so", async () => {
    const label = { headline: "A second calculation differs", tone: "warn", lines: ["AVK's own checks passed on 12 January 2026.", "Another AI worked the figures out again. They do not agree."] };
    routes["/api/assistant/builds"] = [{ ...BUILD, label }];
    routes["/api/assistant/builds/b1"] = { ...BUILD, label, checks: [{ name: "The second calculation agrees", status: "failed" }] };
    await show(<BuildsScreen />);
    await until(() => expect(button(/A second calculation differs/)).toBeDefined());
    await press(/^Decreasing term/);
    await until(() => expect(page()).toContain("They do not agree."));
    expect(button("Use this product")?.disabled).toBe(false);
  });
  it("starts from a description", async () => {
    routes["POST /api/assistant/builds"] = { build_id: "b1" };
    await show(<BuildsScreen />);
    await until(() => expect(button("Build it")?.disabled).toBe(true));
    await fill(document.querySelector("textarea")!, " Cover for 20 years ");
    await press("Build it");
    expect(sent[0]).toEqual({ call: "POST /api/assistant/builds", body: { brief: "Cover for 20 years" } });
  });
  it("says where the files of a discarded one go", async () => {
    await show(<><button>Before</button><BuildsScreen /><ConfirmHost /></>);
    await until(() => expect(button(/^Decreasing term/)).toBeDefined());
    await press(/^Decreasing term/);
    await until(() => expect(button("Discard")).toBeDefined());
    button("Discard")!.focus();
    await press("Discard");
    await until(() => expect(page()).toContain("they move to the folder builds/b1/discarded"));
    await press("Cancel");
    // Closing the question returns to the button that asked it.
    await until(() => expect(document.activeElement).toBe(button("Discard")));
    expect(sent).toEqual([]);
    routes["/api/assistant/builds/b1"] = { ...BUILD, stage: "discarded", status: "stopped", enabled: false };
    await act(async () => client.invalidateQueries());
    await until(() => expect(page()).toContain("Its files are in the folder builds/b1/discarded"));
  });
  it("asks its questions, and takes the usual answer for an empty one", async () => {
    const waiting = { ...BUILD, title: "", stage: "stopped", status: "waiting", files: [], checks: [], questions: [
      { question: "What is paid on surrender?", why: "It changes the cash flows.", usual: "Nothing" },
      { question: "How often are premiums paid?", why: "It sets the timing.", usual: "Monthly" },
    ] };
    routes["/api/assistant/builds"] = [waiting];
    routes["/api/assistant/builds/b1"] = waiting;
    routes["POST /api/assistant/builds/b1/revise"] = waiting;
    await show(<BuildsScreen />);
    await until(() => expect(page()).toContain("Has questions"));
    await press(/^Falls to zero/);
    await until(() => expect(button("Build it with the usual answers")).toBeDefined());
    expect(button("Ask for a change")).toBeUndefined();
    await fill(document.querySelectorAll("textarea")[1], "Once a year");
    await press("Build it");
    expect(sent[0]).toEqual({ call: "POST /api/assistant/builds/b1/revise", body: { text: "1. The usual answer: Nothing\n2. Once a year" } });
  });
});

it("a key is typed hidden, sent once and then forgotten by the page", async () => {
  routes["POST /api/assistant/providers/cloud/test"] = { ok: true, message: "It answers.", latency_ms: 300 };
  await show(<AiSettingsScreen />);
  await until(() => expect(button(/^A service/)).toBeDefined());
  await press(/^A service/);
  const field = document.querySelector<HTMLInputElement>('input[type="password"]')!;
  await fill(field, "test-key-for-this-test");
  await press("Save and test");
  await until(() => expect(sent.map((s) => s.call)).toContain("POST /api/assistant/providers/cloud/test"));
  expect(sent.filter((s) => JSON.stringify(s.body).includes("test-key"))).toHaveLength(1);
  await until(() => expect(document.querySelector<HTMLInputElement>('input[type="password"]')?.value ?? "").toBe(""));
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("test-key");
});

describe("who does what", () => {
  const jobs = { write: "a", explain: "a", check: [], second: "fresh", choices: [{ id: "a", label: "First AI" }] };
  const select = (label: string) => [...document.querySelectorAll("label")].find((l) => l.textContent?.startsWith(label))!.querySelector("select")!;
  const choose = (field: HTMLSelectElement, value: string) => act(async () => {
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });
  it("one AI may do everything, and nobody has to check it", async () => {
    routes["/api/assistant/jobs"] = jobs;
    await show(<AiSettingsScreen />);
    await until(() => expect(page()).toContain("Who does what"));
    expect(page()).toContain("Connect a second AI to choose another one here.");
    await choose(select("Works the figures out again"), "none");
    expect(sent).toEqual([{ call: "PUT /api/assistant/jobs", body: { write: "a", explain: "a", check: [], second: "none" } }]);
  });
  it("others can check, but never the one that writes", async () => {
    routes["/api/assistant/jobs"] = { ...jobs, check: ["b"], second: "others", choices: [...jobs.choices, { id: "b", label: "Second AI" }, { id: "c", label: "Third AI" }] };
    await show(<AiSettingsScreen />);
    await until(() => expect(page()).toContain("Which other AIs"));
    await choose(select("Writes new products"), "b");
    expect(sent[0].body).toEqual({ write: "b", explain: "a", check: [], second: "fresh" });
  });
});

describe("a few small tasks", () => {
  const task = (id: string, ok: boolean | null = null, why = "") => ({ id, label: `Task ${id}`, ok, why });
  it("follow the first test, one after another, and only those not done yet", async () => {
    const row = (routes["/api/assistant/providers"] as object[])[0];
    const tasks = [task("a", true), task("b"), task("c")];
    routes["/api/assistant/providers"] = [{ ...row, configured: true, key_saved: true, tasks }];
    routes["POST /api/assistant/providers/cloud/test"] = { ok: true, message: "It answered.", latency_ms: 300, tasks };
    routes["POST /api/assistant/providers/cloud/tasks/b"] = { ok: false, why: "It lost part of a text." };
    routes["POST /api/assistant/providers/cloud/tasks/c"] = { ok: true, why: "" };
    await show(<AiSettingsScreen />);
    await until(() => expect(button(/^A service/)).toBeDefined());
    await press(/^A service/);
    await press("Save and test");
    await until(() => expect(sent.map((s) => s.call).filter((c) => c.includes("/tasks/"))).toEqual(["POST /api/assistant/providers/cloud/tasks/b", "POST /api/assistant/providers/cloud/tasks/c"]));
    routes["/api/assistant/providers"] = [{ ...row, configured: true, key_saved: true, tasks: [task("a", true), task("b", false, "It lost part of a text."), task("c", true)] }];
    await act(async () => client.invalidateQueries());
    await until(() => expect(page()).toContain("It lost part of a text."));
    expect(button("Try it again")).toBeDefined();
  });
  it("an AI that failed one is not offered for that job, and the page says why", async () => {
    routes["/api/assistant/jobs"] = { write: "a", explain: "a", check: [], second: "fresh", choices: [{ id: "a", label: "First AI", not_for: {} }, { id: "b", label: "Second AI", not_for: { write: "Second AI is not offered to write new products." } }] };
    await show(<AiSettingsScreen />);
    await until(() => expect(page()).toContain("Second AI is not offered to write new products."));
    const names = (label: string) => [...[...document.querySelectorAll("label")].find((l) => l.textContent?.startsWith(label))!.querySelectorAll("option")].map((o) => o.textContent);
    expect(names("Writes new products")).toEqual(["First AI"]);
    expect(names("Answers your questions")).toEqual(["First AI", "Second AI"]);
  });
});

describe("a tool on this computer", () => {
  it("that leaves its folder gets no job until the person says yes", async () => {
    const task = { id: "refuse", label: "Stays in its folder", ok: false, why: "It used a file outside its folder.", accepted: false };
    const held = { ...row, configured: true, tasks: [task] };
    routes["/api/assistant/providers"] = [held];
    routes["POST /api/assistant/providers/codex/accept"] = {};
    await show(<><ConfirmHost /><AiSettingsScreen /></>);
    await until(() => expect(button(/^Codex/)).toBeDefined());
    await press(/^Codex/);
    expect(page()).toContain("gets no job while it does not stay in its folder");
    await press("Let it work all the same");
    await until(() => expect(page()).toContain("AVK can stop it only when it says what it does"));
    routes["/api/assistant/providers"] = [{ ...held, tasks: [{ ...task, accepted: true }] }];
    await press("Let it work");
    await until(() => expect(page()).toContain("You let Codex work although"));
    expect(sent.map((s) => s.call)).toContain("POST /api/assistant/providers/codex/accept");
  });
  const row = { id: "codex", label: "Codex", kind: "tool", base_url: "", models: [], needs_key: false, configured: false, key_saved: false, help_url: "", policies: false, minutes: 20, dollars: 10, notice: ["AVK downloads codex-acp@2.18.0, this version only, and starts it."], tool: { program: "npx", installed: true, download: "codex-acp@2.18.0", licence: "Apache-2.0" } };
  const open = async (given: unknown) => {
    routes["/api/assistant/providers"] = [given];
    await show(<AiSettingsScreen />);
    await until(() => expect(button(/^Codex/)).toBeDefined());
    await press(/^Codex/);
  };
  it("is added after the page says what is started, without rows of policies", async () => {
    routes["POST /api/assistant/providers/codex/test"] = { ok: true, message: "It answered.", latency_ms: 300 };
    await open(row);
    expect(page()).toContain("A tool you already use");
    expect(page()).toContain("this version only, and starts it");
    await press("Agree, download and test");
    expect(sent[0]).toEqual({ call: "PUT /api/assistant/providers/codex", body: { model: "" } });
    await act(async () => document.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());
    await press("Agree, download and test");
    expect(sent.filter((s) => s.call.startsWith("PUT"))[1].body).toEqual({ model: "", policies: true });
  });
  it("cannot be added when its program is missing, and says so when its file has changed", async () => {
    await open({ ...row, problem: "The file of Codex has changed since you agreed to it.", tool: { ...row.tool, installed: false } });
    expect(button("Agree, download and test")!.disabled).toBe(true);
    expect(page()).toContain("The download needs Node.js 22");
    expect(page()).toContain("has changed since you agreed to it");
  });
});

describe("a service at another address", () => {
  const custom = { id: "custom", label: "Another address", kind: "openai_compatible", base_url: "", models: [], needs_key: false, configured: false, key_saved: false, help_url: "" };
  const saved = { ...custom, base_url: "https://gateway.example/v1", models: [{ id: "m1", label: "m1", tools: true, free: false }], configured: true, key_saved: true };
  const field = (label: string) => [...document.querySelectorAll("label")].find((l) => l.firstElementChild?.textContent === label)?.querySelector("input") as HTMLInputElement;
  const open = async (row: unknown) => {
    routes["/api/assistant/providers"] = [row];
    routes["POST /api/assistant/providers/custom/test"] = { ok: true, message: "It answers.", latency_ms: 300 };
    await show(<><ConfirmHost /><AiSettingsScreen /></>);
    await until(() => expect(button(/^Another address/)).toBeDefined());
    await press(/^Another address/);
  };
  it("saves a key with its address, and then says only that one is saved", async () => {
    await open(custom);
    expect(page()).toContain("No key is saved.");
    expect(page()).toContain("A key is only used for the address it was saved for.");
    await fill(field("Address"), "https://gateway.example/v1");
    await fill(field("Model"), "m1");
    await fill(field("Key"), "test-key-for-this-test");
    routes["/api/assistant/providers"] = [saved];
    await press("Save and test");
    expect(sent[0]).toEqual({ call: "PUT /api/assistant/providers/custom", body: { model: "m1", base_url: "https://gateway.example/v1", api_key: "test-key-for-this-test" } });
    await until(() => expect(page()).toContain("A key is saved for this address."));
    expect(field("New key").value).toBe("");
  });
  it("asks for the key again when the address changes, and not for another path of it", async () => {
    await open(saved);
    await fill(field("Address"), "https://gateway.example/v2");
    expect(page()).toContain("A key is saved for this address.");
    await fill(field("Address"), "https://other.example/v1");
    expect(page()).not.toContain("A key is saved for this address.");
    expect(page()).toContain("This is a new address. Paste its key");
    expect(field("Key").placeholder).toBe("");
  });
  it("a service that always needs a key is not saved at a new address without one", async () => {
    await open({ ...saved, needs_key: true });
    expect(button("Save and test")!.disabled).toBe(false);
    await fill(field("Address"), "https://other.example/v1");
    expect(button("Save and test")!.disabled).toBe(true);
    await fill(field("Key"), "another-test-key");
    expect(button("Save and test")!.disabled).toBe(false);
  });
  it("is removed with its key after a question", async () => {
    await open(saved);
    await press("Remove");
    await until(() => expect(page()).toContain("Its key and address are deleted from this computer."));
    expect(sent).toEqual([]);
    routes["/api/assistant/providers"] = [custom];
    await act(async () => document.querySelector<HTMLButtonElement>('[role="alertdialog"] button:last-of-type, [role="dialog"] button:last-of-type')!.click());
    await until(() => expect(page()).toContain("No key is saved."));
    expect(sent.map((s) => s.call)).toEqual(["DELETE /api/assistant/providers/custom"]);
    expect(field("Address").value).toBe("");
  });
});

it("an answer arrives in pieces, with its proposal and the reply to it", async () => {
  const events = (...list: [string, unknown][]) => new Response(list.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join("")).body!;
  routes["POST /api/assistant/threads"] = { thread_id: "t1" };
  routes["POST /api/assistant/threads/t1/messages"] = events(
    ["text", { delta: "I can raise " }], ["text", { delta: "lapses." }],
    ["proposal", { id: "p1", kind: "run", title: "Lapses 10% higher", summary: "", changes: [{ label: "Lapse multiplier", path: "x", before: 1, after: 1.1 }], estimate: null, confirm_label: "Run it" }],
    ["done", {}],
  );
  routes["POST /api/assistant/proposals/p1"] = events(["text", { delta: "Left as it was." }], ["done", {}]);
  await show(<AssistantPanel docked />);
  await until(() => expect(page()).toContain("small-model"));
  await act(async () => useAssistant.getState().ask("Raise lapses by 10%"));
  await until(() => expect(page()).toContain("I can raise lapses."));
  expect(page()).toContain("Lapse multiplier");
  expect(button("Run it")).toBeDefined();
  expect(sent.some((s) => s.call.includes("proposals"))).toBe(false);
  await act(async () => useAssistant.getState().decide("p1", "decline"));
  await until(() => expect(page()).toContain("Left as it was."));
  expect(button("Run it")).toBeUndefined();
});

it("an AI that did not get single policies can be allowed to, in the same answer", async () => {
  const cloud = (routes["/api/assistant/providers"] as object[])[0];
  await show(<AssistantPanel docked />);
  await until(() => expect(page()).toContain("small-model"));
  await act(async () => useAssistant.setState({ items: [{ is: "asked", text: "Which policies changed most?" }, { is: "kept", by: { id: "cloud", name: "A service", model: "m1" } }] }));
  expect(page()).toContain("They stay on this computer until you allow it.");
  routes["PUT /api/assistant/providers/cloud"] = {};
  routes["/api/assistant/providers"] = [{ ...cloud, configured: true, policies: true }];
  await press("Send single policies to A service");
  await until(() => expect(page()).toContain("A service gets single policies now"));
  expect(sent.find((s) => s.call.startsWith("PUT"))?.body).toEqual({ model: "m1", policies: true });
  expect(button("Ask again")).toBeDefined();
});

it("a written report shows its page, and opens, prints and downloads", async () => {
  const url = "/api/assistant/reports/r1";
  routes[url] = "<h1>What moved the liability</h1>";
  const card = { kind: "report", title: "What moved the liability", data: { url, download_url: `${url}?download=1`, file_name: "What-moved.html", summary: "It fell by 214.3k.", policies_named: 0, pack_id: "p" }, sources: [] };
  await show(<AssistantPanel docked />);
  await until(() => expect(page()).toContain("small-model"));
  act(() => useAssistant.setState({ items: [{ is: "card", card: card as never }] }));
  await until(() => expect(document.querySelector("iframe")?.srcdoc).toContain("What moved the liability"));
  expect(document.querySelector("iframe")!.getAttribute("sandbox")).not.toContain("allow-scripts");
  const print = vi.fn();
  Object.assign(document.querySelector("iframe")!.contentWindow!, { print });
  await press("Print");
  expect(print).toHaveBeenCalledOnce();
  expect([...document.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(expect.arrayContaining([url, `${url}?download=1`]));
  expect(page()).toContain("No policy numbers in it.");
});
