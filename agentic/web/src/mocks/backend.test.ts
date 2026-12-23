import { describe, expect, it, vi } from "vitest";
import { suggestions as walkthroughs } from "@/api/walkthroughs";
import { createDemoStore, suggestions } from "./backend";
import catalog from "./fixtures/catalogue.json";
import recordings from "./fixtures/threads.json";
import { readWaterfall } from "@/components/Waterfall";

const identity = { user: "demo-actuary", role: "requester" } as const;

describe("wire recordings of the live service on the demo workspace", () => {
  it("covers the three walkthroughs, a qualified answer and insufficient evidence", async () => {
    const threads = await createDemoStore().client(identity).threads();
    expect(suggestions).toEqual(walkthroughs);
    for (const question of suggestions) {
      expect(threads.find((thread) => thread.question === question)?.status).toBe("answered");
    }
    expect(threads.some((thread) => thread.verdict === "qualified")).toBe(true);
    expect(threads.some((thread) => thread.status === "insufficient_evidence")).toBe(true);
  });

  it("records parity with signed comparison figures in both directions", () => {
    // Q1's official valuations: 1,031,299,785.20 - 1,000,711,799.89 = 30,587,985.31, the
    // movement the recorded answer reports. Reversing the runs negates it.
    const rows = catalog.comparisons.flatMap((comparison) => comparison.rows);
    expect(rows.map((row) => row.parity.verdict)).toEqual(["identical", "different", "different", "identical"]);
    expect([rows[0].delta.value, rows[3].delta.value]).toEqual([0, 0]);
    expect(rows[1].delta.value).toBeCloseTo(30_587_985.31, 2);
    expect(rows[2].delta.value).toBe(-rows[1].delta.value);
    for (const row of rows) expect(row.delta.value).toBe(row.b.value - row.a.value);
  });

  it("records complete, telescoping CSM and AoC bridges", () => {
    const aoc = readWaterfall(recordings.threads[0].answer?.extra.aoc_waterfall);
    if (!aoc) throw new Error("The released answer is missing its recorded AoC waterfall.");
    // AoC: 1,000,711,799.89 + 31,025,860.90 + 8,502.34 - 446,377.94 + 0 = 1,031,299,785.20.
    // CSM: 73,177,495.48 + 1,036,951.12 + 1,388,652.35 + 2,492,185.24 - 1,508,050.11
    //      - 8,182,871.60 = 68,404,362.47. Both close within the value tolerance
    //      (1e-6 relative plus a 1e-5 money floor).
    expect(aoc.steps.map((step) => step.value?.toFixed(2))).toEqual([
      "1000711799.89", "31025860.90", "8502.34", "-446377.94", "0.00", "1031299785.20",
    ]);
    const csm = catalog.waterfalls.find((bridge) => bridge.steps[0].value?.toFixed(2) === "73177495.48");
    if (!csm) throw new Error("The recorded unit-linked CSM roll-forward is missing.");
    for (const bridge of [csm, aoc]) {
      expect(bridge.closes).toBe(true);
      const amounts = bridge.steps.map((step) => step.value ?? NaN);
      const closing = amounts.at(-1)!;
      const total = amounts.slice(0, -1).reduce((value, movement) => value + movement, 0);
      expect(Math.abs(total - closing)).toBeLessThanOrEqual(1e-6 * Math.abs(closing) + 1e-5);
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

  it("shows an answer that waits for its release to a reviewer only", async () => {
    const demo = createDemoStore();
    const read = async (role: "requester" | "reviewer") => {
      const api = demo.client({ ...identity, role });
      const card = (await api.interrupts()).find((item) => item.kind === "release_answer")!;
      return { api, card, view: await api.thread(card.thread_id) };
    };
    const reviewer = await read("reviewer");
    expect(reviewer.card.payload).toHaveProperty("draft");
    expect(reviewer.view.draft).toBeTruthy();
    const [item] = reviewer.view.evidence!;
    expect((await reviewer.api.evidence(reviewer.card.thread_id, item.evidence_id)).item).toEqual(item);
    const requester = await read("requester");
    expect(Object.keys(requester.card.payload)).toEqual(["reason"]);
    expect(requester.view.summary).toEqual(reviewer.view.summary);
    expect(requester.view.draft ?? requester.view.evidence).toBeUndefined();
    await expect(requester.api.evidence(requester.card.thread_id, item.evidence_id)).rejects.toMatchObject({ status: 404 });
  });

  it("binds the requested valuation pair and carries it into a follow-up", async () => {
    vi.useFakeTimers();
    try {
      const api = createDemoStore().client(identity);
      const { selection } = await api.thread(recordings.threads[0].summary.thread_id);
      if (!selection) throw new Error("The walkthrough requires two recorded valuations.");
      const request = { question: suggestions[0], selection: selection.selection };
      const { thread_id } = await api.ask(request);
      await vi.runAllTimersAsync();
      const result = await api.thread(thread_id);
      expect(result.selection).toMatchObject({ selection: request.selection, source: "request" });
      expect(result.answer?.extra?.selection?.run_ids).toEqual({
        "UNIT_LINKED:opening_valuation": selection.opening.run_id,
        "UNIT_LINKED:closing_valuation": selection.closing.run_id,
      });
      await api.ask({ question: "Explain these valuations", thread_id });
      await vi.runAllTimersAsync();
      expect((await api.thread(thread_id)).selection).toMatchObject({
        selection: request.selection, source: "thread",
      });
    } finally {
      vi.useRealTimers();
    }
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
