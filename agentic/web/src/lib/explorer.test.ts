import { describe, expect, it } from "vitest";
import { formatShock, matchesFigure, releasedBridge, turnActivity } from "./explorer";
import type { AnswerRecord, EvidenceItem, ThreadEvent } from "@/api/types";

const event = (seq: number, props: Partial<ThreadEvent> = {}): ThreadEvent => ({
  seq, thread_id: "thread", at: "", kind: "status", message: "", ...props,
});
const figure = (id: string, parents: string[] = []) => ({
  evidence_id: id, measure: "ul.be_reserve", provenance: { parents, run_ids: ["run"] },
}) as EvidenceItem;

describe("results explorer", () => {
  it("links a displayed result to its evidence parents, in either direction", () => {
    const parent = figure("parent");
    const result = figure("delta", ["parent"]);
    expect(matchesFigure(parent, result)).toBe(true);
    expect(matchesFigure(result, parent)).toBe(true);
    expect(matchesFigure(result, figure("unrelated"))).toBe(false);
  });

  it("counts tool calls per turn and excludes job polls from the budget", () => {
    const activity = turnActivity([
      event(1, { message: "Question received" }),
      event(2, { kind: "tool_call", message: "actuarial-data/get_measure" }),
      event(3, { message: "Question received" }),
      event(4, { kind: "tool_call", message: "valuation-engine/wait_job" }),
      event(5, { kind: "tool_call", message: "actuarial-data/compare_runs" }),
    ]);
    expect(activity.map((turn) => turn.calls)).toEqual([1, 1]);
  });

  it("formats the recorded shock magnitude as a signed percentage", () => {
    expect(formatShock(-0.005)).toBe("-0.50%");
    expect(formatShock(0.02)).toBe("+2.00%");
    expect(formatShock(null)).toBe("Size unavailable");
  });

  it("uses the released bridge derivation instead of a later graph candidate", () => {
    const bridge = (id: string, parent: string, output: string) => ({
      ...figure(id, [parent]), shape: "scalar",
      provenance: { ...figure(id, [parent]).provenance,
        function: "avk_agents.analytics.crossbasis.bridge", arguments: { output } },
    } as EvidenceItem);
    const opening = bridge("opening", "audited-terms", "Opening");
    const closing = bridge("closing", "audited-terms", "Closing");
    const alternative = bridge("alternative", "other-terms", "Closing");
    const record = { evidence_ids: [opening.evidence_id] } as AnswerRecord;
    expect(releasedBridge(record, [opening, closing, alternative])).toEqual([opening, closing]);
  });
});
