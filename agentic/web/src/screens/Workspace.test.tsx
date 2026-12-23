// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { suggestions } from "@/api/walkthroughs";
import { StreamRejected } from "@/api/events";
import type { AnswerRecord, ThreadSummary } from "@/api/types";
import { card, mount, service, settle, summary, thread } from "@/testing/harness";
import { Workspace } from "./Workspace";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());
const nothing = () => new Promise<never>(() => {});
const answer = (id: string, extra: Partial<AnswerRecord> = {}) => ({
  answer_id: `answer-${id}`, thread_id: id, question: "Earlier question", user_id: "demo-actuary", status: "answered",
  verdict: "pass", markdown: "The earlier answer.", draft_sha256: "", evidence_ids: [], appendix: [], citations: [],
  approvals: [], audit: null, created_at: "2026-01-01T00:00:00Z", ...extra,
}) as AnswerRecord;
const activity = () => screen.host.querySelector(".timeline-panel")?.textContent;

it("stops calling the activity live when the connection drops", async () => {
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [summary("one", { status: "running" })], thread: async () => thread("one", { status: "running" }),
    stream: async (_id, options) => { options.onState?.("connected"); return nothing(); },
  }));
  expect(activity()).toContain("Live");
  await screen.show(<Workspace id="one" />, "reconnecting");
  expect(activity()).not.toContain("Live");
  expect(activity()).toContain("Paused");
});

it("reports a refused activity stream as stopped", async () => {
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [summary("one", { status: "running" })], thread: async () => thread("one", { status: "running" }),
    stream: async (_id, options) => {
      options.onState?.("connecting");
      throw new StreamRejected("Event stream unavailable (HTTP 403).");
    },
  }));
  expect(activity()).toContain("Stopped");
  expect(activity()).not.toContain("Connecting");
  expect(activity()).not.toContain("Waiting for activity");
});

it("says a finished thread without events has no recorded activity", async () => {
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [summary("one")], thread: async () => thread("one"), events: async () => [],
  }));
  expect(activity()).toContain("No activity was recorded");
  expect(activity()).not.toContain("Waiting for activity");
});

it("keeps the open thread when a newer one reaches the top of the list", async () => {
  let threads: ThreadSummary[] = [summary("one")];
  screen = await mount(<Workspace />, service({
    threads: async () => threads, thread: async (id) => thread(id), events: async () => [],
  }));
  expect(screen.host.querySelector(".thread-header h2")?.textContent).toBe("Question one");
  threads = [summary("two"), summary("one")];
  await screen.refetch("threads");
  expect(screen.host.querySelectorAll(".thread-link")).toHaveLength(2);
  expect(screen.host.querySelector(".thread-header h2")?.textContent).toBe("Question one");
});

it("shows the decision a follow-up waits for even when an earlier answer is retained", async () => {
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [], events: async () => [],
    thread: async () => thread("one", { status: "awaiting_human", verdict: null }, { answer: answer("one"), pending: [card("d1")] }),
  }));
  expect(screen.text()).toContain("Review decision");
  expect(screen.host.querySelector(".thread-body")?.textContent).toContain("Earlier answer");
});

it("shows a running follow-up as running, above the earlier answer", async () => {
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [], events: async () => [],
    thread: async () => thread("one", { status: "running", verdict: null }, { answer: answer("one") }),
  }));
  expect(screen.host.querySelector(".thread-body")?.textContent).toContain("Gathering evidence");
});

it("names a qualified answer the same way in the list and the thread header", async () => {
  const state = { status: "answered", verdict: "qualified" } as const;
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [summary("one", state)], events: async () => [],
    thread: async () => thread("one", state, { answer: answer("one", { verdict: "qualified" }) }),
  }));
  const chip = (scope: string) => screen.host.querySelector(`${scope} .chip`)?.textContent;
  expect(chip(".thread-header")).toBe(chip(".thread-meta"));
});

it("does not promise a plan or an audit once the turn has ended", async () => {
  screen = await mount(<Workspace id="one" />, service({
    threads: async () => [], events: async () => [], thread: async () => thread("one", { status: "failed", verdict: null }),
  }));
  await screen.click("Task plan");
  expect(screen.host.querySelector(".thread-body")?.textContent).toContain("No task plan");
  await screen.click("Audit");
  expect(screen.host.querySelector(".thread-body")?.textContent).toContain("No audit report");
});

it("stops saying a thread is loading when it cannot load", async () => {
  const load = vi.fn(async () => { throw new Error("No thread has this id."); });
  screen = await mount(<Workspace id="gone" />, service({ threads: async () => [], thread: load }));
  expect(screen.text()).toContain("No thread has this id.");
  await screen.click("Try again");
  await settle();
  expect(load).toHaveBeenCalledTimes(2);
});

it("does not say data is loading while the service is out of reach", async () => {
  screen = await mount(<p />, service({}));
  await screen.show(<Workspace id="one" />, "reconnecting");
  expect(screen.text()).not.toContain("Loading thread");
  expect(screen.text()).toContain("Waiting for the service to reconnect");
});

it("sends a question once when the form is submitted twice", async () => {
  const ask = vi.fn(nothing);
  screen = await mount(<Workspace id="new" />, service({ threads: async () => [], ask }));
  await screen.click(suggestions[0]);
  const form = screen.host.querySelector("form")!;
  await act(async () => {
    for (let i = 0; i < 2; i++) form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  expect(ask).toHaveBeenCalledTimes(1);
});
