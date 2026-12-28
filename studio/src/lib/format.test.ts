import { describe, expect, it, vi } from "vitest";
import { axisLabels } from "@/components/LineChart";
import { columnFormat, exact, fmtCell, fmtCompact, fmtMonth, fmtPct, fmtStep, isCode, keys, parseCsv, shown, toCsv } from "./format";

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

describe("numbers to read", () => {
  it("show zero as a dash, negatives in brackets and say when there is none", () => {
    expect(fmtCell(0)).toBe("–");
    expect(fmtCell(-1234.5)).toBe("(1,234.50)");
    expect(fmtCell(1234.5)).toBe("1,234.50");
    expect(fmtCell(null)).toBe("n/a");
    expect(fmtPct(-2.5)).toBe("(2.50%)");
    expect(fmtPct(2.5)).toBe("+2.50%");
    expect(fmtPct(null)).toBe("n/a");
  });

  it("keep one number of decimals in a column", () => {
    const format = columnFormat([1200, 3.5, 0.25]);
    expect([1200, 3.5, 0.25].map(format)).toEqual(["1,200.00", "3.50", "0.25"]);
    expect(format(0.0001)).toBe("1.00e-4");
    expect(columnFormat([1200, 7])(1200)).toBe("1,200");
  });
});

describe("numbers on charts and tiles", () => {
  it("share one unit and one number of decimals on an axis", () => {
    expect(axisLabels([-50000, 0, 50000, 100000])).toEqual(["(50k)", "0", "50k", "100k"]);
    expect(axisLabels([0, 2_500_000, 5_000_000])).toEqual(["0", "2.5m", "5.0m"]);
    expect(axisLabels([0, 0.05, 0.1])).toEqual(["0", "0.05", "0.10"]);
  });
  it("put a negative in brackets when shortened", () => {
    expect(fmtCompact(-1_234_567)).toBe("(1.23m)");
    expect(fmtCompact(null)).toBe("n/a");
  });
  it("leave policy numbers, years and steps without separators", () => {
    for (const column of ["Policy_Number", "Projection_Step", "year", "cohort", "attained_age"]) expect(isCode(column)).toBe(true);
    for (const column of ["Sum_Assured", "Premium", "lives", "stage"]) expect(isCode(column)).toBe(false);
  });
});

describe("shortcuts", () => {
  it("are named as on this computer's keyboard", () => {
    const agent = vi.spyOn(navigator, "userAgent", "get");
    agent.mockReturnValue("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)");
    expect(keys("K")).toBe("⌘K");
    agent.mockReturnValue("Mozilla/5.0 (X11; Linux x86_64)");
    expect(keys("K")).toBe("Ctrl K");
    agent.mockRestore();
  });
});

describe("projection steps as dates", () => {
  it("say the valuation date for steps 0 and 1 and the month after that", () => {
    expect([0, 1, 2, 13].map((step) => fmtStep("2025-12-31", step))).toEqual(["31 Dec 2025", "31 Dec 2025", "Feb 2026", "Jan 2027"]);
    expect(fmtMonth("2025-06-30", 7)).toBe("Jan 2026");
    expect(fmtMonth("", 7)).toBe("month 7");
  });
});
