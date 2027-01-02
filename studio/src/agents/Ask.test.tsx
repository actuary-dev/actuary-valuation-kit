// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { StreamRejected } from "@/agents/events";
import { useQuestions } from "@/agents/lib/useDraft";
import { go } from "@/agents/places";
import type { AnswerRecord, EngineRun, ThreadSummary } from "@/agents/types";
import { card, mount, nothing, service, settle, summary, thread } from "@/agents/testing";
import { navigate } from "@/shell/router";
import { AskPage } from "./Ask";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());
const answer = (id: string, extra: Partial<AnswerRecord> = {}) => ({
  answer_id: `answer-${id}`, thread_id: id, question: "Earlier question", user_id: "demo-actuary", status: "answered",
  verdict: "pass", markdown: "The earlier answer.", draft_sha256: "", evidence_ids: [], appendix: [], citations: [],
  approvals: [], audit: null, created_at: "2026-01-01T00:00:00Z", ...extra,
}) as AnswerRecord;
const run = (run_id: string, product = "TERM", extra: Partial<EngineRun> = {}) => ({
  run_id, valuation_date: "2025-12-31", products: [product], status: "completed", run_type: "Valuation", purpose: `Run ${run_id}`, created_at: run_id, ...extra,
}) as unknown as EngineRun;
const runs = async () => [run("2"), run("1")];
const SUGGESTION = "What is the best-estimate liability of Term, and did it change?";
const activity = () => [...screen.host.querySelectorAll("section")].find((panel) => panel.querySelector("h2")?.textContent === "Activity")?.textContent;

it("stops calling the activity live when the connection drops", async () => {
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [summary("one", { status: "running" })], thread: async () => thread("one", { status: "running" }),
    stream: async (_id, options) => { options.onState?.("connected"); return nothing(); },
  }));
  expect(activity()).toContain("Live");
  await screen.show(<AskPage id="one" />, false);
  expect(activity()).not.toContain("Live");
  expect(activity()).toContain("Paused");
});

it("reports a refused activity stream as stopped", async () => {
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [summary("one", { status: "running" })], thread: async () => thread("one", { status: "running" }),
    stream: async (_id, options) => {
      options.onState?.("connecting");
      throw new StreamRejected("Event stream unavailable (HTTP 403).");
    },
  }));
  expect(activity()).toContain("Stopped");
  expect(activity()).not.toContain("Connecting");
  expect(activity()).not.toContain("Waiting for the first step");
});

it("says a finished thread without events has no recorded activity", async () => {
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [summary("one")], thread: async () => thread("one"), events: async () => [],
  }));
  expect(activity()).toContain("No activity was recorded");
  expect(activity()).not.toContain("Waiting for the first step");
});

it("keeps the open thread when a newer one reaches the top of the list", async () => {
  let threads: ThreadSummary[] = [summary("one")];
  screen = await mount(<AskPage />, service({
    threads: async () => threads, thread: async (id) => thread(id), events: async () => [],
  }));
  expect(screen.host.querySelector("header h2")?.textContent).toBe("Question one");
  threads = [summary("two"), summary("one")];
  await screen.refetch("threads");
  expect(screen.host.querySelectorAll("li a")).toHaveLength(2);
  expect(screen.host.querySelector("header h2")?.textContent).toBe("Question one");
});

it("shows the decision a follow-up waits for even when an earlier answer is retained", async () => {
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [], events: async () => [],
    thread: async () => thread("one", { status: "awaiting_human", verdict: null }, { answer: answer("one"), pending: [card("d1")] }),
  }));
  expect(screen.text()).toContain("Decide");
  expect(screen.host.textContent).toContain("The answer before");
});

it("shows a running follow-up as running, above the earlier answer", async () => {
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [], events: async () => [],
    thread: async () => thread("one", { status: "running", verdict: null }, { answer: answer("one") }),
  }));
  expect(screen.host.textContent).toContain("Gathering evidence");
});

it("names a qualified answer the same way in the list and the thread header", async () => {
  const state = { status: "answered", verdict: "qualified" } as const;
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [summary("one", state)], events: async () => [],
    thread: async () => thread("one", state, { answer: answer("one", { verdict: "qualified" }) }),
  }));
  const text = (scope: string) => screen.host.querySelector(scope)?.textContent;
  expect(text("header")).toContain("Qualified");
  expect(text("li a")).toContain("Qualified");
});

it("does not promise a plan or an audit once the turn has ended", async () => {
  screen = await mount(<AskPage id="one" />, service({
    threads: async () => [], events: async () => [], thread: async () => thread("one", { status: "failed", verdict: null }),
  }));
  await screen.click("How it was made");
  expect(screen.host.textContent).toContain("No plan");
  await screen.click("Checks");
  expect(screen.host.textContent).toContain("No checks");
});

it("stops saying a thread is loading when it cannot load", async () => {
  const load = vi.fn(async () => { throw new Error("No thread has this id."); });
  screen = await mount(<AskPage id="gone" />, service({ threads: async () => [], thread: load }));
  expect(screen.text()).toContain("No thread has this id.");
  await screen.click("Try again");
  await settle();
  expect(load).toHaveBeenCalledTimes(2);
});

it("does not say data is loading while the service is out of reach", async () => {
  screen = await mount(<p />, service({}));
  await screen.show(<AskPage id="one" />, false);
  expect(screen.text()).not.toContain("Loading the question");
  expect(screen.text()).toContain("Waiting for the studio to answer again");
});

it("sends a question once when the form is submitted twice", async () => {
  const ask = vi.fn(nothing);
  screen = await mount(<AskPage id="new" />, service({ threads: async () => [], runs, ask }));
  await screen.click(SUGGESTION);
  const form = screen.host.querySelector("form")!;
  await act(async () => {
    for (let i = 0; i < 2; i++) form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  expect(ask).toHaveBeenCalledTimes(1);
});

/** Writes a question, sends it and opens the page again before the service has answered. */
async function reopened() {
  let answers!: { accept: () => void; refuse: () => void };
  const ask = vi.fn(() => new Promise<ThreadSummary>((resolve, reject) => {
    answers = { accept: () => resolve(summary("sent")), refuse: () => reject(new Error("Try again later.")) };
  }));
  go("ask", "new");
  screen = await mount(<AskPage id="new" />, service({ threads: async () => [], runs, ask }));
  await screen.click(SUGGESTION);
  await screen.click("Ask");
  await screen.show(null);
  await screen.show(<AskPage id="new" />);
  const end = async (how: "accept" | "refuse") => { await act(async () => answers[how]()); await settle(); };
  return { ask, end, text: () => screen.host.querySelector("textarea")!.value };
}

it("does not send a question twice when its page is opened again", async () => {
  const { ask, end, text } = await reopened();
  expect(text()).toBe(SUGGESTION);
  await screen.click("Ask");
  await end("accept");
  expect(ask).toHaveBeenCalledTimes(1);
  expect(text()).toBe("");
  expect(window.location.search).toBe("?thread=sent");
});

it("offers a refused question again", async () => {
  const { ask, end, text } = await reopened();
  await end("refuse");
  expect(text()).toBe(SUGGESTION);
  await screen.click("Ask");
  expect(ask).toHaveBeenCalledTimes(2);
});

it("stays where the reader went while a question was being sent", async () => {
  const { end, text } = await reopened();
  navigate("results");
  await end("accept");
  expect(window.location.pathname).toBe("/results");
  expect(text()).toBe("");
});

it("keeps the drafts of two people apart", async () => {
  const api = service({ threads: async () => [], runs });
  screen = await mount(<AskPage id="new" />, api);
  await screen.click(SUGGESTION);
  await screen.close();
  useQuestions.setState({ drafts: { "demo-actuary ": { text: "Mine" } } });
  screen = await mount(<AskPage id="new" />, api, { user: "rita", role: "reviewer" });
  expect(screen.host.querySelector("textarea")!.value).toBe("");
});

it("starts with the last two valuations of the only product, until the reader removes them", async () => {
  const ask = vi.fn(nothing);
  screen = await mount(<AskPage id="new" />, service({ threads: async () => [], runs, ask }));
  const about = () => screen.host.querySelector('[aria-label="What the question is about"]')?.textContent;
  expect(about()).toContain("Run 1");
  expect(about()).toContain("Run 2");
  await screen.click(SUGGESTION);
  await screen.click("Ask");
  expect(ask).toHaveBeenCalledWith(expect.objectContaining({ question: SUGGESTION, selection: expect.objectContaining({ product: "TERM", opening_run_id: "1", closing_run_id: "2" }) }));
  await screen.click("Remove them");
  expect(about()).toBeUndefined();
});

it("suggests questions about what each product holds, and leaves the product to the reader", async () => {
  const all = async () => [run("4", "UNIT_LINKED"), run("3", "UNIT_LINKED"), run("s", "UNIT_LINKED", { run_type: "Sensitivities" }), ...await runs()];
  screen = await mount(<AskPage id="new" />, service({ threads: async () => [], runs: all }));
  expect(screen.button(/reserve of Unit Linked less sensitive/)).toBeTruthy();
  expect(screen.button(/reserve of Term less sensitive/)).toBeUndefined();
  expect(screen.host.querySelector('[aria-label="What the question is about"]')).toBeNull();
  await screen.click(SUGGESTION);
  expect(screen.host.querySelector('[aria-label="What the question is about"]')!.textContent).toContain("Term");
});

it("says what is missing before a question is asked about nothing", async () => {
  const left_out = [{ name: "Old run", reason: "Another version of AVK made it. Run it again to use it here." }];
  screen = await mount(<AskPage id="new" />, service({ threads: async () => [], runs: async () => [run("1")], studioRuns: async () => ({ reading: false, left_out }) }));
  expect(screen.text()).toContain("There is one valuation of Term, “Run 1”.");
  expect(screen.text()).toContain("“Old run” is not listed. Another version of AVK made it.");
  await screen.click("Set up a run");
  expect(window.location.pathname).toBe("/setup");
});

it("lets a viewer read but not ask", async () => {
  screen = await mount(<AskPage id="new" />, service({ threads: async () => [] }), { user: "vic", role: "viewer" });
  expect(screen.text()).toContain("A viewer cannot ask");
  expect(screen.button("Ask")!.disabled).toBe(true);
});
