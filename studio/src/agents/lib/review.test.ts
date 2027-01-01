import { describe, expect, it } from "vitest";
import type { ReviewQueueItem, ReviewRecord } from "@/agents/types";
import {
  applyAction, draftProblems, emptyDraft, historyRows, moveCriterion, nextWaiting, queueGroups,
  reviewBlock, reviewRequest, shortcut, type ReviewDraft,
} from "./review";

const item: ReviewQueueItem = {
  answer_id: "ans_1", answer_sha256: "a".repeat(64), thread_id: "t1", question: "Why?",
  requester_id: "demo-analyst", status: "answered", verdict: "pass", created_at: "2026-12-01T09:00:00Z",
  section: "review", flags: [], current: null, reviews: 0,
};
const record = (id: string, sha = "a".repeat(64)): ReviewRecord => ({
  review_id: id, answer_id: "ans_1", answer_sha256: sha, thread_id: "t1", requester_id: "demo-analyst",
  reviewer_id: "demo-reviewer", role: "reviewer", created_at: "2026-12-01T10:00:00Z", verdict: "sign_off",
  scores: { clarity: 4, caveats: 4, no_over_claiming: 4, overall: 4 }, comment: "", failure: null, supersedes: null,
});

describe("rubric shortcuts", () => {
  it("scores the active criterion and moves to the next, stopping at overall", () => {
    expect(shortcut({ key: "4" }, "clarity")).toEqual({ kind: "score", criterion: "clarity", value: 4, next: "caveats" });
    expect(shortcut({ key: "5" }, "overall")).toMatchObject({ criterion: "overall", next: "overall" });
    expect(shortcut({ key: "6" }, "clarity")).toBeNull();
    expect(shortcut({ key: "0" }, "clarity")).toBeNull();
  });
  it("moves between criteria and picks verdicts, ignoring modified keys", () => {
    expect(shortcut({ key: "ArrowDown" }, "caveats")).toEqual({ kind: "move", criterion: "no_over_claiming" });
    expect(shortcut({ key: "k" }, "clarity")).toEqual({ kind: "move", criterion: "clarity" });
    expect(shortcut({ key: "r" }, "clarity")).toEqual({ kind: "verdict", verdict: "reject" });
    expect(shortcut({ key: "C", shiftKey: true }, "clarity")).toBeNull(); // shift+c is not a shortcut
    expect(shortcut({ key: "s", ctrlKey: true }, "clarity")).toBeNull();
    expect(shortcut({ key: "Enter", metaKey: true }, "clarity")).toEqual({ kind: "submit" });
    expect(moveCriterion("clarity", -1)).toBe("clarity");
  });
});

describe("review drafts", () => {
  it("lists what blocks submission until the draft is complete", () => {
    expect(draftProblems(emptyDraft)).toEqual([
      "Score clarity.", "Score caveats.", "Score no over-claiming.", "Score overall.", "Choose a verdict.",
    ]);
    let draft: ReviewDraft = emptyDraft;
    for (const [criterion, value] of [["clarity", 4], ["caveats", 3], ["no_over_claiming", 5], ["overall", 4]] as const) {
      draft = applyAction(draft, { kind: "score", criterion, value, next: criterion });
    }
    draft = applyAction(draft, { kind: "verdict", verdict: "reject" });
    expect(draftProblems(draft)).toEqual(["Name the failure category."]);
    draft = { ...draft, failure: "over_claim", comment: "  Claims a cause the evidence does not rank.  " };
    expect(reviewRequest(item, draft)).toEqual({
      answer_id: "ans_1", answer_sha256: "a".repeat(64), verdict: "reject",
      scores: { clarity: 4, caveats: 3, no_over_claiming: 5, overall: 4 },
      comment: "Claims a cause the evidence does not rank.", failure: "over_claim",
    });
    const withComments = applyAction(draft, { kind: "verdict", verdict: "sign_off_with_comments" });
    expect(withComments.failure).toBeNull();
    expect(draftProblems({ ...withComments, comment: " " })).toEqual(["Write the comments."]);
    expect(() => reviewRequest(item, emptyDraft)).toThrow("incomplete");
  });
});

describe("four-eyes rule and history", () => {
  it("blocks other roles and the requester, in any letter case", () => {
    expect(reviewBlock({ user: "demo-reviewer", role: "reviewer" }, item)).toBeNull();
    expect(reviewBlock({ user: "demo-reviewer", role: "admin" }, item)).toMatch(/reviewer role/);
    expect(reviewBlock({ user: " Demo-Analyst", role: "reviewer" }, item)).toMatch(/four-eyes/);
  });
  it("marks the current, superseded and stale reviews, newest first", () => {
    const current = record("rev_3");
    const rows = historyRows([record("rev_1", "b".repeat(64)), record("rev_2"), current], { ...item, current });
    expect(rows.map(({ record: r, state }) => [r.review_id, state])).toEqual([
      ["rev_3", "current"], ["rev_2", "superseded"], ["rev_1", "stale"],
    ]);
  });
  it("groups the queue by section and picks the next waiting answer", () => {
    const queue = {
      items: [item, { ...item, answer_id: "ans_2", section: "annotation" as const, flags: ["audit_qualified" as const] },
        { ...item, answer_id: "ans_3", section: "reviewed" as const }],
      released: 3, reviewed: 1, signed_off: 1,
    };
    expect(queueGroups(queue).map((group) => [group.key, group.items.map((i) => i.answer_id)])).toEqual([
      ["review", ["ans_1"]], ["annotation", ["ans_2"]], ["reviewed", ["ans_3"]],
    ]);
    expect(nextWaiting(queue, "ans_1")).toBe("ans_2");
    expect(nextWaiting(queue, "ans_2")).toBe("ans_1");
    expect(nextWaiting({ ...queue, items: [queue.items[2]] }, "ans_3")).toBeUndefined();
  });
});
