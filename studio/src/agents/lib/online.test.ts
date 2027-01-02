import { describe, expect, it } from "vitest";
import type { OnlineMetricRate, OnlineQueueItem } from "@/agents/types";
import { metricStatus, onlineItems, rateLabel, thresholdLabel } from "./online";

const rate = (passed: number, total: number, threshold: number | null,
  within_budget: boolean | null = null): OnlineMetricRate =>
  ({ passed, total, rate: total ? passed / total : null, threshold, within_budget });

describe("online metric rates against the §14 thresholds", () => {
  it("distinguishes no observations from a measured failure", () => {
    expect(metricStatus(rate(0, 0, 1))).toBe("unavailable");
    expect(metricStatus(rate(0, 2, 1))).toBe("below");
  });

  it("compares the counts with an inclusive threshold", () => {
    // 1,999 of 2,000 is 99.95%: below a 100% threshold, and shown to two decimals.
    expect(rateLabel(1999 / 2000)).toBe("99.95%");
    expect(metricStatus(rate(1999, 2000, 1))).toBe("below");
    expect(metricStatus(rate(2000, 2000, 1))).toBe("met");
    // 19 of 20 is exactly 95%: it meets 0.95; 18 of 20 (90%) does not.
    expect(metricStatus(rate(19, 20, 0.95))).toBe("met");
    expect(metricStatus(rate(18, 20, 0.95))).toBe("below");
    expect(rateLabel(null)).toBe("—");
  });

  it("judges latency and tokens by the class medians, not the share within budget", () => {
    // 1 of 2 answers within its class budget: the class median can still meet the budget.
    expect(metricStatus(rate(1, 2, null, true))).toBe("met");
    // Every answer within budget except the ones that move a class median over it.
    expect(metricStatus(rate(3, 5, null, false))).toBe("below");
    // Tokens recorded by no live model: nothing to judge.
    expect(metricStatus(rate(0, 0, null, null))).toBe("unavailable");
    expect(thresholdLabel(rate(1, 2, null, true))).toBe("Class median within budget");
    expect(thresholdLabel(rate(1, 2, 1))).toBe("100%");
  });
});

describe("the annotation queue", () => {
  const item = (answer_id: string, created_at: string, reasons: OnlineQueueItem["reasons"]): OnlineQueueItem => ({
    answer_id, created_at, reasons, answer_sha256: "a".repeat(64), thread_id: "t", question: "q",
    requester_id: "demo-analyst", status: "answered", verdict: "pass", section: "annotation",
    flags: [], current: null, reviews: 0,
  });
  const items = [
    item("ans_c", "2026-12-12T00:00:00Z", ["latency"]),
    item("ans_b", "2026-12-10T00:00:00Z", ["sampled_for_review"]),
    item("ans_a", "2026-12-10T00:00:00Z", ["numeric_fidelity", "latency"]),
  ];

  it("lists the oldest first, then by answer id", () => {
    expect(onlineItems(items, "").map((entry) => entry.answer_id)).toEqual(["ans_a", "ans_b", "ans_c"]);
  });

  it("filters by any of an item's reasons", () => {
    expect(onlineItems(items, "latency").map((entry) => entry.answer_id)).toEqual(["ans_a", "ans_c"]);
    expect(onlineItems(items, "privacy")).toEqual([]);
  });
});
