import { describe, expect, it, vi } from "vitest";
import { createDemoStore, suggestions } from "./backend";
import catalog from "./fixtures/catalogue.json";
import recordings from "./fixtures/threads.json";
import { readWaterfall } from "@/components/Waterfall";

const identity = { user: "demo-actuary", role: "requester" } as const;

describe("invented wire recordings", () => {
  it("covers the three walkthroughs, a qualified answer and insufficient evidence", async () => {
    const threads = await createDemoStore().client(identity).threads();
    expect(suggestions).toHaveLength(3);
    for (const question of suggestions) {
      expect(threads.find((thread) => thread.question === question)?.status).toBe("answered");
    }
    expect(threads.some((thread) => thread.verdict === "qualified")).toBe(true);
    expect(threads.some((thread) => thread.status === "insufficient_evidence")).toBe(true);
  });

  it("records parity with signed comparison figures in both directions", () => {
    // 133,450,000 − 125,000,000 = 8,450,000. Reversing the runs negates the movement.
    const rows = catalog.comparisons.flatMap((comparison) => comparison.rows);
    expect(rows.map((row) => row.delta.value)).toEqual([0, 8_450_000, -8_450_000, 0]);
    expect(rows.map((row) => row.parity.verdict)).toEqual(["identical", "different", "different", "identical"]);
    for (const row of rows) expect(row.delta.value).toBe(row.b.value - row.a.value);
  });

  it("records complete, telescoping CSM and AoC bridges", () => {
    const aoc = readWaterfall(recordings.threads[0].answer?.extra.aoc_waterfall);
    if (!aoc) throw new Error("The released answer is missing its recorded AoC waterfall.");
    // CSM: 51m + 4.1m + 0.9m + 0.2m + 0m − 3.2m = 53m.
    // AoC: 125m + 1.25m + 6.2m + 1.45m − 0.45m = 133.45m.
    for (const bridge of [catalog.waterfalls[0], aoc]) {
      expect(bridge.closes).toBe(true);
      expect(bridge.max_residual).toBe(0);
      const amounts = bridge.steps.map((step) => step.value ?? NaN);
      expect(amounts.slice(0, -1).reduce((value, movement) => value + movement, 0)).toBe(amounts.at(-1));
    }
  });

  it("enforces reviewer-only overrides in the demo transport", async () => {
    const demo = createDemoStore();
    const requester = demo.client(identity);
    const override = (await requester.interrupts()).find((item) => item.kind === "approve_override")!;
    const resume = { interrupt_id: override.interrupt_id, decision: "approve" } as const;
    await expect(requester.resume(override.thread_id, resume)).rejects.toMatchObject({ status: 403 });
    const reviewer = demo.client({ ...identity, role: "reviewer" });
    await reviewer.resume(override.thread_id, resume);
    expect((await reviewer.interrupts()).some((item) => item.interrupt_id === override.interrupt_id)).toBe(false);
  });

  it("keeps prior answers and their evidence available after a follow-up", async () => {
    vi.useFakeTimers();
    try {
      const api = createDemoStore().client(identity);
      const original = (await api.answers())[0];
      const priorEvidence = await api.evidence(original.thread_id, original.evidence_ids[0]);
      await api.ask({ thread_id: original.thread_id, question: suggestions[2] });
      await vi.runAllTimersAsync();
      expect((await api.thread(original.thread_id)).answer?.answer_id).not.toBe(original.answer_id);
      expect(await api.answer(original.answer_id)).toEqual(original);
      expect(await api.evidence(original.thread_id, original.evidence_ids[0])).toEqual(priorEvidence);
    } finally {
      vi.useRealTimers();
    }
  });
});
