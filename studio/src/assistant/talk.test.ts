import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { progressOf } from "@/api/builds";
import { takeEvents, type AssistantEvent, type Proposal, type Provider } from "@/api/assistant";
import type { RunScope } from "@/api/scopes";
import type { RunFileInfo, RunMeta } from "@/api/types";
import { reasons, runBefore } from "@/features/Answer";
import { Prose } from "@/components/Prose";
import { groups } from "@/features/AiSettings";
import { matching, questionsFor, whatIf } from "@/lib/questions";
import { heard, replay, type Talk } from "@/store/assistant";
import { clean } from "@/store/quickRun";
import { typed } from "./ProposalCard";

const none: Talk = { items: [], suggestions: [] };
const all = (events: AssistantEvent[]) => events.reduce(heard, none);
const proposal = (id: string) => ({ id, title: id, changes: [] }) as unknown as Proposal;

describe("the event stream", () => {
  it("gives whole events and keeps the unfinished one", () => {
    const { events, rest } = takeEvents('event: text\ndata: {"delta":"a"}\n\nevent: text\ndata: {"de');
    expect(events).toEqual([{ event: "text", data: { delta: "a" } }]);
    expect(rest).toBe('event: text\ndata: {"de');
  });
  it("reads the same wherever the network cuts it", () => {
    const sent = 'event: text\r\ndata: {"delta":"a"}\r\n\r\n: ping\r\n\r\nevent: done\r\ndata: {}\r\n\r\n';
    for (let cut = 0; cut <= sent.length; cut++) {
      const first = takeEvents(sent.slice(0, cut));
      const second = takeEvents(first.rest + sent.slice(cut));
      expect([...first.events, ...second.events].map((e) => e.event)).toEqual(["text", "done"]);
    }
  });
  it("skips a damaged event and reads the next", () => {
    expect(takeEvents('event: card\ndata: {oops\n\nevent: done\ndata: {}\n\n').events).toEqual([{ event: "done", data: {} }]);
  });
});

describe("a conversation", () => {
  it("joins the pieces of a text, and updates a step in place", () => {
    const talk = all([
      { event: "tool", data: { id: "1", label: "Reads the run", status: "running" } },
      { event: "tool", data: { id: "2", label: "Finds the drivers", status: "running" } },
      { event: "tool", data: { id: "1", label: "Reads the run", status: "done" } },
      { event: "text", data: { delta: "It rose " } },
      { event: "text", data: { delta: "by 2%." } },
    ]);
    expect(talk.items).toHaveLength(2);
    expect(talk.items[0]).toMatchObject({ is: "tools", steps: [{ id: "1", status: "done" }, { id: "2", status: "running" }] });
    expect(talk.items[1]).toEqual({ is: "text", text: "It rose by 2%." });
  });
  it("retires a proposal when a changed one arrives", () => {
    const talk = all([{ event: "proposal", data: proposal("p1") }, { event: "proposal", data: proposal("p2") }]);
    expect(talk.items).toMatchObject([{ decision: "replaced" }, { decision: "open" }]);
  });
  it("leaves out a screen it does not know", () => {
    expect(all([{ event: "open", data: { screen: "nowhere" } } as AssistantEvent]).items).toEqual([]);
  });
  it("comes back with a decided proposal closed and the last one still open", () => {
    const stored = replay([
      { role: "user", text: "Raise lapses" },
      { role: "assistant", events: [{ event: "proposal", data: proposal("p1") }] },
      { role: "user", text: "Now mortality" },
      { role: "assistant", events: [{ event: "proposal", data: proposal("p2") }, { event: "text", data: { delta: "Ready." } }] },
    ]);
    expect(stored.items.filter((i) => i.is === "proposal").map((i) => i.decision)).toEqual(["replaced", "open"]);
  });
  it("comes back with what was decided, when the store says so", () => {
    const stored = replay([{ role: "assistant", events: [{ event: "proposal", data: { ...proposal("p1"), decision: "approve" } }, { event: "proposal", data: { ...proposal("p2"), decision: "decline" } }] }]);
    expect(stored.items).toMatchObject([{ decision: "approved" }, { decision: "declined" }]);
  });
  it("starts the answer to a decision on a new line", () => {
    const said = (delta: string) => ({ role: "assistant" as const, events: [{ event: "text" as const, data: { delta } }] });
    expect(replay([said("Nothing runs yet."), said("Nothing was run.")]).items).toEqual([{ is: "text", text: "Nothing runs yet.\n\nNothing was run." }]);
  });
  it("sends a typed number as a number and words as words", () => {
    expect(typed({ label: "Lapse", path: "x", before: 1, after: 1.1 }, "1,200.5").after).toBe(1200.5);
    expect(typed({ label: "Lapse", path: "x", before: 1, after: 1.1 }, "high").after).toBe("high");
    expect(typed({ label: "Basis", path: "x", before: "a", after: "b" }, "12").after).toBe("12");
  });
});

const file = (name: string, run_type: string, more = {}) => ({ file: name, run_type, products: ["TERM"], valuation_date: "2025-12-31", cases: 0, roll_forward: false, problem: null, ...more }) as unknown as RunFileInfo;
const run = (id: string, created: string, more = {}) => ({ id, label: id, workspace: "w", run_file: "a.json", run_type: "Valuation", status: "completed", products: ["TERM"], created, ...more }) as unknown as RunMeta;

describe("the questions on the home page", () => {
  const files = [file("v.json", "Valuation"), file("c.json", "Valuation", { cases: 4 }), file("s.json", "StressCapital"), file("r.json", "IFRS17", { roll_forward: true }), file("bad.json", "IFRS17", { problem: "No basis" })];
  const shocks = ["mortality", "lapse", "interest"];
  const newest = run("b", "2026-01-02", { valuation_date: "2025-12-31" });
  const before = run("a", "2026-01-01", { valuation_date: "2025-12-31" });
  const answer = (typed: string, runs = [newest, before]) => matching(typed, questionsFor(files, runs, "w", shocks, typed))[0];

  it("come from what the book can run", () => {
    const found = matching("", questionsFor(files, [], "w", shocks));
    expect(found.map((q) => q.id)).toEqual(["run-v.json", "what-if", "sensitivities", "run-s.json", "run-r.json"]);
    expect(found[0].text).toBe("What are the liabilities of this book on 31 December 2025?");
    expect(matching("", questionsFor([], [], "w", []))).toEqual([]);
  });
  it("offer to compare only two finished runs of one kind in this book", () => {
    const offered = (runs: RunMeta[]) => questionsFor(files, runs, "w", shocks).find((q) => q.id === "compare");
    expect(offered([newest, before])?.deed).toEqual({ is: "compare", a: "a", b: "b" });
    for (const other of [{ run_type: "IFRS17" }, { workspace: "x" }, { status: "failed" }])
      expect(offered([newest, run("a", "2026-01-01", { valuation_date: "2025-12-31", ...other })])).toBeUndefined();
  });
  it.each([
    ["value my own policy file", "import"],
    ["what if deaths go up by 10%", "what-if"],
    ["what if interest falls by 1%", "what-if"],
    ["which policies drive the change", "policies"],
    ["compare this month with last month", "months"],
    ["what changed since last quarter", "months"],
    ["do the same as last month", "again"],
    ["what does this run not cover?", "cover"],
    ["change the mortality rates", "rate"],
    ["run it again like last month", "again"],
    ["show me the reserve of one policy and why", "policy"],
    ["IFRS 17 opening to closing", "run-r.json"],
    ["capital under stress", "run-s.json"],
    ["give me an Excel I can check by hand", "workbook"],
    ["export the results to Excel", "excel"],
    ["import this month's policies", "import"],
    ["how do I upload my file", "import"],
    ["send my colleague something they can open", "pack"],
    ["what is my solvency margin", "run-s.json"],
  ])("understand “%s”", (typed, id) => expect(answer(typed).id).toBe(id));
  it("open the policy that is named", () => {
    expect(answer("show the reserve of policy KL-100007 and why")).toMatchObject({ id: "policy", deed: { policy: "KL-100007" } });
    expect(answer("policy number 12")).toMatchObject({ deed: { policy: "12" } });
  });
  it("follow the run that is open", () => {
    const pack = (open: string | null) => matching("send it", questionsFor(files, [newest, before], "w", shocks, "send it", open))[0].deed;
    expect([pack("a"), pack(null), pack("gone")]).toMatchObject([{ run: "a" }, { run: "b" }, { run: "b" }]);
  });
  it("say so when nothing fits", () => expect(answer("football")).toBeUndefined());
  it.each(["explain my data", "which of my policies lapse first?", "what happens if I import a file with errors?", "is the interest rate in my file right?"])(
    "leave “%s” to the assistant", (typed) => expect(answer(typed)?.asked?.test(typed) && answer(typed).id).not.toBe("import"));
  it("compare with an earlier month wherever it was valued", () => {
    const november = run("n", "2026-01-03", { workspace: "other", valuation_date: "2025-11-30" });
    expect(answer("compare this month with last month", [november, newest, before]).deed).toEqual({ is: "compare", a: "n", b: "b" });
    // The later date is this month, also when last month was valued after it.
    const rerun = run("n", "2026-01-03", { valuation_date: "2025-11-30" });
    expect(answer("compare this month with last month", [rerun, newest, before]).deed).toEqual({ is: "compare", a: "n", b: "b" });
    expect(answer("compare this month with last month").deed).toEqual({ is: "page", screen: "import" });
  });
  it("offer to set up what the book has no run file for", () => {
    const found = questionsFor([file("v.json", "Valuation")], [], "w", shocks, "capital under stress");
    expect(matching("capital under stress", found)[0].deed).toEqual({ is: "page", screen: "setup" });
  });
});

describe("a what-if in words", () => {
  it.each([
    ["what if deaths go up by 10%", "Deaths 10% higher", { mortality: { Multiplicative: 1.1 } }],
    ["what if interest falls by 1%", "Interest 1 percentage point lower", { interest: { Additive: -0.01 } }],
    ["interest up 50bp", "Interest 0.5 percentage points higher", { interest: { Additive: 0.005 } }],
    ["what if 25 percent fewer people surrender?", "Lapses 25% lower", { lapse: { Multiplicative: 0.75 } }],
    ["what if expenses rise", "Expenses 10% higher", { expense: { Multiplicative: 1.1 } }],
  ])("%s", (typed, label, shocks) => {
    const found = whatIf(typed)!;
    expect(found.label).toBe(label);
    expect(found.case.Shocks).toEqual(shocks);
    expect(found.case.Name).toMatch(/^[A-Za-z0-9][A-Za-z0-9 _.-]*$/);
  });
  it.each(["what moved", "what if deaths and lapses both rise by 10%", "what if deaths fall by 120%", "the lapse table"])("leaves “%s” alone", (typed) => expect(whatIf(typed)).toBeNull());
});

describe("a link in an answer", () => {
  const html = (text: string) => renderToStaticMarkup(createElement(Prose, { text }));
  it("leads to the site it names", () => {
    expect(html("See [the prices](https://example.com/a?b=1).")).toContain('href="https://example.com/a?b=1"');
    expect(html("See [the prices](https://example.com/a?b=1).")).toContain("the prices</a> (example.com).");
  });
  it("stays text when the address is not a secure site", () => {
    for (const address of ["javascript:alert(1)", "http://example.com", "data:text/html,x"]) {
      expect(html(`[label](${address})`)).not.toContain("<a");
      expect(html(`[label](${address})`)).toContain("label");
    }
  });
});

describe("what a result is read against", () => {
  it("is the latest earlier run of the same kind, from the same run file first", () => {
    const now = run("now", "2026-01-05");
    const runs = [now, run("later", "2026-01-06"), run("failed", "2026-01-04", { status: "failed" }), run("other", "2026-01-03", { run_file: "b.json" }), run("same", "2026-01-02"), run("ifrs", "2026-01-04", { run_type: "IFRS17" })];
    expect(runBefore(now, runs)?.id).toBe("same");
    expect(runBefore(runs[4], runs)).toBeUndefined();
    const book = (id: string, follows = "") => ({ id, name: id, folder: "", created: "", origin: "import", note: "", follows });
    const jan = run("jan", "2026-02-01", { workspace: "jan", valuation_date: "2026-01-31" }), dec = run("dec", "2026-01-01", { workspace: "dec", valuation_date: "2025-12-31" });
    expect(runBefore(jan, [jan, dec, now], [book("dec"), book("jan", "dec")])?.id).toBe("dec");
    expect(runBefore(jan, [jan, dec, now], [book("dec"), book("jan")])).toBeUndefined();
  });
  it("says nothing when the edits are the same", () => {
    expect(reasons([], [])).toEqual([]);
  });
});

describe("a press that starts a run at once", () => {
  const scope = (more = {}) => ({ state: "ready", stale: [], changes: [], timing: { low: 1, high: 5 }, ...more }) as unknown as RunScope;
  it("stops at the review when something was edited or it takes minutes", () => {
    expect(clean(scope())).toBe(true);
    expect(clean(scope({ changes: [{ kind: "table", name: "lapse" }] }))).toBe(false);
    expect(clean(scope({ timing: { low: 100, high: 900 } }))).toBe(false);
    expect(clean(scope({ state: "checking" }))).toBe(false);
  });
});

it("puts free services on this computer first", () => {
  const provider = (id: string, more: Partial<Provider>) => ({ id, label: id, kind: "openai_compatible", needs_key: true, models: [], ...more }) as unknown as Provider;
  const found = groups([provider("paid", { models: [{ id: "m", label: "m", tools: true, free: false }] }), provider("here", { kind: "local", needs_key: false, models: [{ id: "l", label: "l", tools: true, free: true }] })]);
  expect(found[0].items.map((p) => p.id)).toEqual(["here"]);
  expect(found.at(-1)!.items.map((p) => p.id)).toEqual(["paid"]);
});

it("reads the stage of a build, known or not", () => {
  expect(progressOf({ stage: "compile" })).toMatchObject({ is: "working", label: "Compiling" });
  expect(progressOf({ stage: "ready" }).is).toBe("ready");
  expect(progressOf({ stage: "ready", enabled: true }).is).toBe("in use");
  expect(progressOf({ stage: "waiting_for_model" })).toMatchObject({ is: "working", at: -1, label: "Waiting for model" });
});
