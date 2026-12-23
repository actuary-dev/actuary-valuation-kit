import { describe, expect, it } from "vitest";
import { basisLabel, caseLabel, outputLabel, productLabel, tableLabel } from "./labels";

describe("bases", () => {
  it("read as words", () => {
    expect(["reserving", "be", "mc"].map(basisLabel)).toEqual(["Reserving", "Best estimate", "Market consistent"]);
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

describe("products, tables and cases", () => {
  it("read as words in sentence case", () => {
    expect(["CREDIT_LIFE", "UNIT_LINKED", "TERM"].map(productLabel)).toEqual(["Credit life", "Unit-linked", "Term"]);
    expect(["policies_term", "lapse_rates_ul", "policies_accidental_death", "mortality", "ifrs17_initial_expenses_term"].map(tableLabel)).toEqual(["Term policies", "Unit-linked lapse rates", "Accidental death policies", "Mortality", "Term IFRS 17 initial expenses"]);
    expect(["StressCapital", "lapse_up", "Base"].map(caseLabel)).toEqual(["Stress capital", "lapse up", "Base"]);
  });
});
