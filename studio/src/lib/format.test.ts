import { describe, expect, it } from "vitest";
import { columnLabel, exact, parseCsv, shown, toCsv } from "./format";

describe("number display in editors", () => {
  it("shows 15 significant digits but keeps the exact value", () => {
    const value = 0.1 + 0.2;
    expect(shown(value)).toBe("0.3");
    expect(exact(value)).toBe("0.30000000000000004");
    expect(shown(1.1 * 0.004)).toBe("0.0044");
    expect(shown("DEMO1")).toBe("DEMO1");
    expect(shown(null)).toBe("");
  });
});

describe("CSV", () => {
  it("round-trips quotes, commas and CRLF", () => {
    const columns = ["name", "value"];
    const rows = [["a, b", "1"], ['say "hi"', "2"]];
    expect(parseCsv(toCsv(columns, rows).replace(/\n/g, "\r\n"))).toEqual({ columns, rows });
  });

  it("drops blank lines and reads tab-separated paste", () => {
    expect(parseCsv("x\ty\n\n1\t2\n")).toEqual({ columns: ["x", "y"], rows: [["1", "2"]] });
  });
});

describe("column labels", () => {
  it("names the basis", () => {
    expect(columnLabel("cashflows_be_reserves_BE")).toBe("be reserves (BE)");
    expect(columnLabel("cashflows_gross_reserve_pp_reserving")).toBe("gross reserve pp (reserving)");
    expect(columnLabel("total_capital")).toBe("total capital");
  });
});
