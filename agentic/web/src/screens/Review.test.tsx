// @vitest-environment jsdom
import { act } from "react";
import { afterEach, expect, it, vi } from "vitest";
import type { AnswerRecord, ReviewQueueItem, ReviewRecord } from "@/api/types";
import { mount, service, settle } from "@/testing/harness";
import { Review } from "./Review";

let screen: Awaited<ReturnType<typeof mount>>;
afterEach(() => screen.close());
const reviewer = { user: "rita", role: "reviewer" } as const;
const item = (id: string): ReviewQueueItem => ({
  answer_id: id, answer_sha256: id.repeat(8), thread_id: `t-${id}`, question: `Question ${id}`, requester_id: "demo-actuary",
  status: "answered", verdict: "pass", created_at: "2026-01-01T00:00:00Z", section: "review", flags: [], current: null, reviews: 0,
});
const queue = (...ids: string[]) => ({ items: ids.map(item), released: ids.length, reviewed: 0, signed_off: 0 });
const answer = async (id: string) => ({ answer_id: id, thread_id: `t-${id}`, question: `Question ${id}`, markdown: "Text",
  status: "answered", verdict: "pass", evidence_ids: [], appendix: [], citations: [], approvals: [], audit: null }) as unknown as AnswerRecord;
const heading = () => screen.host.querySelector(".review-grid h2:not(.panel-head h2)")?.textContent;
const press = (key: string, init: KeyboardEventInit = {}) => act(async () => {
  window.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init }));
});
const score = async () => { for (const key of ["4", "4", "4", "4", "s"]) await press(key); };

it("keeps the open answer when the queue order changes", async () => {
  let data = queue("a", "b");
  screen = await mount(<Review />, service({ onlineQueue: async () => ({ waiting: 0, items: [] }), reviewQueue: async () => data, reviews: async () => [], answer }), reviewer);
  expect(heading()).toBe("Question a");
  data = queue("b", "a");
  await screen.refetch("review-queue");
  expect(heading()).toBe("Question a");
});

it("ties the recorded message to the answer it is about", async () => {
  const review = vi.fn(async () => ({ review_id: "r1", answer_id: "a", verdict: "sign_off" }) as ReviewRecord);
  screen = await mount(<Review id="a" />, service({ onlineQueue: async () => ({ waiting: 0, items: [] }), reviewQueue: async () => queue("a", "b"), reviews: async () => [], answer, review }), reviewer);
  await score();
  await press("Enter", { ctrlKey: true });
  await settle();
  expect(screen.text()).toContain("Review recorded");
  await screen.show(<Review id="b" />);
  expect(screen.text()).not.toContain("Review recorded");
});

it("ignores rubric keys while a review is being recorded", async () => {
  const review = vi.fn(() => new Promise<never>(() => {}));
  screen = await mount(<Review id="a" />, service({ onlineQueue: async () => ({ waiting: 0, items: [] }), reviewQueue: async () => queue("a"), reviews: async () => [], answer, review }), reviewer);
  await score();
  await press("Enter", { ctrlKey: true });
  await press("r");
  await press("Enter", { ctrlKey: true });
  expect(review).toHaveBeenCalledTimes(1);
  expect(screen.host.querySelector(".verdict-button.sign_off")?.getAttribute("aria-checked")).toBe("true");
});

it("does not try to record a review while disconnected", async () => {
  const review = vi.fn(async () => { throw new Error("sent"); });
  const api = service({ onlineQueue: async () => ({ waiting: 0, items: [] }), reviewQueue: async () => queue("a"), reviews: async () => [], answer, review });
  screen = await mount(<Review id="a" />, api, reviewer);
  await score();
  await screen.show(<Review id="a" />, "reconnecting");
  await press("Enter", { ctrlKey: true });
  expect(review).not.toHaveBeenCalled();
});

it("stops saying an answer is loading when it cannot load", async () => {
  screen = await mount(<Review id="a" />, service({ onlineQueue: async () => ({ waiting: 0, items: [] }), reviewQueue: async () => queue("a"), reviews: async () => [],
    answer: async () => { throw new Error("No released answer has this id."); } }), reviewer);
  expect(screen.text()).toContain("No released answer has this id.");
  expect(screen.text()).not.toContain("Loading answer");
});
