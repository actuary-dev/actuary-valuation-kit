import { describe, expect, it } from "vitest";
import { BASIS_OPTIONS, componentLabel, summaryText, basisLabel, caseLabel, outputLabel, productLabel, tableLabel } from "./labels";

describe("bases", () => {
  it("read as words", () => {
    expect(["reserving", "be", "mc"].map(basisLabel)).toEqual(["Reserving", "Best estimate", "Market consistent"]);
  });
});

describe("output files", () => {
  it("are named by what they hold, with their case and folder", () => {
    expect(outputLabel({ kind: "aggregate", path: "TERM_Base_aggregate_output.csv", case: "Base" })).toBe("Totals by month · Base");
    expect(outputLabel({ kind: "rollforward", path: "IFRS17_rollforward.csv", case: null })).toBe("IFRS 17 roll-forward");
    expect(outputLabel({ kind: "seriatim", path: "Opening/TERM_Base_seriatim_output.csv", case: "Base" })).toBe("Policy results · Base · Opening");
    expect(outputLabel({ kind: "table", path: "stress_losses.csv" })).toBe("Stress losses");
  });
});

describe("products, tables and cases", () => {
  it("read as words in sentence case", () => {
    expect(["CREDIT_LIFE", "UNIT_LINKED", "TERM"].map(productLabel)).toEqual(["Credit life", "Unit-linked", "Term"]);
    expect(["policies_term", "lapse_rates_ul", "policies_accidental_death", "mortality", "ifrs17_initial_expenses_term"].map(tableLabel)).toEqual(["Term policies", "Unit-linked lapse rates", "Accidental death policies", "Mortality", "Term IFRS 17 initial expenses"]);
    expect(["StressCapital", "lapse_up", "Base"].map(caseLabel)).toEqual(["Stress capital", "Lapse up", "Base"]);
  });
});

describe("components and bases", () => {
  it("reads a formula component as words", () => {
    expect(componentLabel("LivesAndExits")).toBe("Lives and exits");
    expect(componentLabel("MarketConsistentValue")).toBe("Market consistent value");
  });
  it("reads a product's summary line as words and leaves other lines alone", () => {
    expect(summaryText("TERM: 200 policies; 16 tables; bases reserving, be; 372 months; 1 scenario")).toBe(
      "Term: 200 policies; 16 tables; bases reserving, best estimate; 372 months; 1 scenario",
    );
    expect(summaryText("NOTE: a line of another kind")).toBe("NOTE: a line of another kind");
  });
  it("offers the best estimate first", () => {
    expect(BASIS_OPTIONS.map(([code]) => code)).toEqual(["be", "reserving", "mc"]);
  });
});
