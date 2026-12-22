import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { WHOLE_NAMES, WORDS, basisLabel, columnLabel, outputLabel, readable } from "./labels";

/** One dictionary of plain strings from the replica workbook's module. */
function python(name: string): Record<string, string> {
  const source = readFileSync("../src/avk/replication/labels.py", "utf8");
  const body = source.slice(source.indexOf(`\n${name} = {`)).split("\n}")[0];
  return Object.fromEntries([...body.matchAll(/^ {4}"(\w+)": "([^"]+)",$/gm)].map((found) => [found[1], found[2]]));
}

describe("readable names", () => {
  it("use the vocabulary of the replica workbook", () => {
    expect(WORDS).toEqual(python("WORDS"));
    expect(WHOLE_NAMES).toEqual(python("WHOLE_NAMES"));
    for (const [code, label] of Object.entries(python("BASES"))) expect(basisLabel(code)).toBe(label);
  });

  it("say an output column with its basis", () => {
    expect(columnLabel("cashflows_be_reserves_BE")).toBe("Best estimate reserves");
    expect(columnLabel("cashflows_gross_reserve_pp_reserving")).toBe("Gross reserve per policy · Reserving");
    expect(columnLabel("MCEV_pvfp_MC")).toBe("Present value of future profits · Market consistent");
    expect(columnLabel("decrements_lives_if")).toBe("Lives in force");
    expect(columnLabel("total_capital")).toBe("Total capital");
    expect(columnLabel("Projection_Step")).toBe("Projection step");
    expect(readable("csm_opening")).toBe("CSM opening");
  });
});

describe("output files", () => {
  it("are named by what they hold, with their case and folder", () => {
    expect(outputLabel({ kind: "aggregate", path: "TERM_Base_aggregate_output.csv", case: "Base" })).toBe("Totals by step · Base");
    expect(outputLabel({ kind: "rollforward", path: "IFRS17_rollforward.csv", case: null })).toBe("IFRS 17 roll-forward");
    expect(outputLabel({ kind: "seriatim", path: "Opening/TERM_Base_seriatim_output.csv", case: "Base" })).toBe("Policy results · Base · Opening");
    expect(outputLabel({ kind: "table", path: "stress_losses.csv" })).toBe("Stress losses");
  });
});
