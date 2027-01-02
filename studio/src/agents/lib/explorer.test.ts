import { expect, it } from "vitest";
import type { AnswerRecord, EvidenceItem } from "@/agents/types";
import { formatShock, matchesFigure, releasedBridge } from "./explorer";

const figure = (id: string, parents: string[] = []) => ({
  evidence_id: id, measure: "ul.be_reserve", provenance: { parents, run_ids: ["run"] },
}) as EvidenceItem;

it("links a displayed result to its evidence parents, in either direction", () => {
  const parent = figure("parent");
  const result = figure("delta", ["parent"]);
  expect(matchesFigure(parent, result)).toBe(true);
  expect(matchesFigure(result, parent)).toBe(true);
  expect(matchesFigure(result, figure("unrelated"))).toBe(false);
});

it("formats the recorded shock magnitude as a signed percentage", () => {
  expect(formatShock(-0.005)).toBe("-0.50%");
  expect(formatShock(0.02)).toBe("+2.00%");
  expect(formatShock(null)).toBe("Size unavailable");
});

it("uses the released bridge derivation instead of a later graph candidate", () => {
  const bridge = (id: string, parent: string, output: string) => ({
    ...figure(id, [parent]), shape: "scalar",
    provenance: { ...figure(id, [parent]).provenance, function: "avk_agents.analytics.crossbasis.bridge", arguments: { output } },
  } as EvidenceItem);
  const opening = bridge("opening", "audited-terms", "Opening");
  const closing = bridge("closing", "audited-terms", "Closing");
  const alternative = bridge("alternative", "other-terms", "Closing");
  const record = { evidence_ids: [opening.evidence_id] } as AnswerRecord;
  expect(releasedBridge(record, [opening, closing, alternative])).toEqual([opening, closing]);
});
