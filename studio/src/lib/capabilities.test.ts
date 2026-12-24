import { describe, expect, it } from "vitest";
import type { ColumnSummary } from "@/api/types";
import { headlineAmounts, unsupportedRunTypes, type Capability } from "./capabilities";

const row = (product: string, run_mode: string, basis: string | null, supported: boolean | null): Capability => ({ product, run_mode, basis, supported });

describe("what a run can do", () => {
  const table = [
    row("TERM", "StressCapital", null, null),
    row("TERM", "IFRS17", null, null),
    row("DEFERRED_ANNUITY", "Valuation", "be", true),
    row("DEFERRED_ANNUITY", "StressCapital", "reserving", false),
    row("DEFERRED_ANNUITY", "StressCapital", "be", false),
    row("DEFERRED_ANNUITY", "IFRS17", "be", false),
  ];

  it("names the products that rule a run type out and leaves undeclared ones to the check", () => {
    expect(unsupportedRunTypes(table, ["TERM"])).toEqual({});
    const found = unsupportedRunTypes(table, ["TERM", "DEFERRED_ANNUITY"]);
    expect(Object.keys(found).sort()).toEqual(["IFRS17", "StressCapital", "TechnicalProvisions"]);
    expect(found.IFRS17).toBe("not available for Deferred annuity.");
  });
});

describe("the amounts that describe a book", () => {
  const numeric = (name: string): ColumnSummary => ({ name, dtype: "float", nulls: 0, distinct: 9, minimum: 1, maximum: 3, total: 4 });
  const names = (...columns: string[]) => headlineAmounts(columns.map(numeric)).map((c) => c.name);

  it("uses each product's own columns", () => {
    expect(names("Policy Term (Years)", "Premium Payment Term", "Sum Assured", "Premium Amount", "Premium Frequency")).toEqual(["Sum Assured", "Premium Amount"]);
    expect(names("Loan Amount", "EMI amount", "Premium", "Interest Rate")).toEqual(["Loan Amount", "Premium"]);
    expect(names("Single Premium", "Monthly Income", "Guarantee Period (Months)")).toEqual(["Monthly Income", "Single Premium"]);
    expect(names("Premium Frequency", "Annualised Premium", "Sum Assured", "Paid Up Sum Assured", "Premiums Paid To Date")).toEqual(["Sum Assured", "Annualised Premium"]);
    expect(names("Face Amount", "Planned Premium", "Premium Pattern", "Account Value")).toEqual(["Face Amount", "Planned Premium"]);
    expect(names("Premium Amount", "Premium Payment Term", "Account Value", "Premiums Paid to Date", "Monthly Income")).toEqual(["Account Value", "Premium Amount"]);
  });

  it("shows nothing for a table without amounts", () => {
    expect(names("Policy Status", "Distribution Channel")).toEqual([]);
    expect(headlineAmounts([{ name: "Sum Assured", dtype: "text", nulls: 0, distinct: 2 }])).toEqual([]);
  });
});
