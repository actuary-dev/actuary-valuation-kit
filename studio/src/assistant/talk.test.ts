import { describe, expect, it } from "vitest";
import { progressOf } from "@/api/builds";
import { takeEvents, type AssistantEvent, type Proposal, type Provider } from "@/api/assistant";
import type { RunScope } from "@/api/scopes";
import type { RunFileInfo, RunMeta } from "@/api/types";
import { reasons, runBefore } from "@/features/Answer";
import { groups } from "@/features/AiSettings";
import { matching, questionsFor } from "@/lib/questions";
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
  const files = [file("v.json", "Valuation"), file("c.json", "Valuation", { cases: 4 }), file("s.json", "StressCapital"), file("bad.json", "IFRS17", { problem: "No basis" })];
  it("come from what the book can run", () => {
    const found = questionsFor(files, [], false);
    expect(found.map((q) => q.id)).toEqual(["run-v.json", "run-c.json", "run-s.json"]);
    expect(found[0].text).toBe("What are the liabilities of this book on 31 December 2025?");
  });
  it("offer to compare only two finished runs of one kind", () => {
    const newest = run("b", "2026-01-02");
    expect(questionsFor(files, [newest, run("a", "2026-01-01")], false)[0].deed).toEqual({ is: "compare", a: "a", b: "b" });
    expect(questionsFor(files, [newest, run("a", "2026-01-01", { run_type: "IFRS17" })], false).some((q) => q.id === "compare")).toBe(false);
  });
  it("answer to other words for the same thing", () => {
    const found = questionsFor(files, [], false);
    expect(matching("what is my solvency margin", found)[0].id).toBe("run-s.json");
    expect(matching("football", found)).toEqual([]);
    expect(matching("", found)).toEqual(found);
  });
});

describe("what a result is read against", () => {
  it("is the latest earlier run of the same kind, from the same run file first", () => {
    const now = run("now", "2026-01-05");
    const runs = [now, run("later", "2026-01-06"), run("failed", "2026-01-04", { status: "failed" }), run("other", "2026-01-03", { run_file: "b.json" }), run("same", "2026-01-02"), run("ifrs", "2026-01-04", { run_type: "IFRS17" })];
    expect(runBefore(now, runs)?.id).toBe("same");
    expect(runBefore(runs[4], runs)).toBeUndefined();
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
