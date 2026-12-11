import { describe, expect, it } from "vitest";
import { linkAnswer } from "./answer";
import fixtures from "@/mocks/fixtures/threads.json";
import type { AnswerRecord, ThreadView } from "@/api/types";

// The recorded fixtures mix thread shapes (pending, insufficient, answered), so read them typed.
const threads = (fixtures as unknown as { threads: ThreadView[] }).threads;

describe("released answer links", () => {
  it("links each of the eleven displayed renderer amounts to its own evidence", () => {
    // The recorded Q1 draft has eleven evidence placeholders and eleven appendix rows.
    const record = threads[0].answer as AnswerRecord;
    const linked = linkAnswer(record);
    expect(linked.aligned).toBe(true);
    expect(linked.markdown).toContain(`[30,587,985.31](#evidence-${record.appendix[0].evidence_id})`);
    expect(linked.markdown).toContain(`[31,025,860.90](#evidence-${record.appendix[7].evidence_id})`);
    expect(linked.markdown.match(/#evidence-/g)).toHaveLength(11);
    expect(linked.markdown).toContain("#citation-1");
    expect(linked.markdown).not.toContain("Evidence appendix");
  });

  it("retains the rendered caveat of the qualified answer", () => {
    const record = threads[2].answer as AnswerRecord;
    expect(linkAnswer(record).markdown).toContain(record.audit?.caveats?.[0]);
  });

  it("does not link a negative amount to an unrelated positive value in a legacy record", () => {
    const record = threads[0].answer as AnswerRecord;
    const [first, second, third] = record.appendix;
    const linked = linkAnswer({
      ...record, draft: null, markdown: "The stored movement was -10.00.",
      appendix: [{ ...first, formatted: "10.00" }, { ...second, formatted: "-10.00" }, { ...third, formatted: "-10.00" }],
    });
    expect(linked.markdown).toBe("The stored movement was -10.00.");
  });
});
