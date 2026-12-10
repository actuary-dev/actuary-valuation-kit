import { describe, expect, it } from "vitest";
import { linkAnswer } from "./answer";
import fixtures from "@/mocks/fixtures/threads.json";
import type { AnswerRecord } from "@/api/types";

describe("released answer links", () => {
  it("preserves the four displayed renderer amounts as distinct evidence links", () => {
    const record = fixtures.threads[0].answer as AnswerRecord;
    const linked = linkAnswer(record);
    expect(linked.aligned).toBe(true);
    expect(linked.markdown).toContain(`[125.00m](#evidence-${record.appendix[0].evidence_id})`);
    expect(linked.markdown).toContain(`[6.20m](#evidence-${record.appendix[3].evidence_id})`);
    expect(linked.markdown.match(/#evidence-/g)).toHaveLength(4);
    expect(linked.markdown).toContain("#citation-1");
    expect(linked.markdown).not.toContain("Evidence appendix");
  });

  it("retains the rendered caveat of the qualified answer", () => {
    const record = fixtures.threads[2].answer as AnswerRecord;
    expect(linkAnswer(record).markdown).toContain(record.audit?.caveats?.[0]);
  });

  it("does not link a negative amount to an unrelated positive value in a legacy record", () => {
    const record = fixtures.threads[0].answer as AnswerRecord;
    const [first, second, third] = record.appendix;
    const linked = linkAnswer({
      ...record, draft: null, markdown: "The stored movement was -10.00.",
      appendix: [{ ...first, formatted: "10.00" }, { ...second, formatted: "-10.00" }, { ...third, formatted: "-10.00" }],
    });
    expect(linked.markdown).toBe("The stored movement was -10.00.");
  });
});
