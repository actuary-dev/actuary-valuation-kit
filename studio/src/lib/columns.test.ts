import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { columnLabel, inCurrency, readable, prose, variableHint } from "./columns";

const cases = JSON.parse(readFileSync("../tests/outputs/label_cases.json", "utf8")) as Record<"columns" | "words", Record<string, string>>;

describe("plain names", () => {
  it("are those the engine gives", () => {
    for (const [name, label] of Object.entries(cases.columns)) expect(columnLabel(name), name).toBe(label);
    for (const [name, label] of Object.entries(cases.words)) expect(readable(name), name).toBe(label);
  });

  it("read the same whichever way a result file spells the column", () => {
    expect(columnLabel("mcev_ifrs_bel_BE")).toBe(columnLabel("MCEV_IFRS_BEL_BE"));
  });

  it("show the variable in capitals, marked as one", () => {
    expect(variableHint("cashflows_net_reserve_pp_reserving")).toBe("Variable: CASHFLOWS_NET_RESERVE_PP_RESERVING");
  });
});

describe("units", () => {
  it("are $ unless the run records a currency", () => {
    expect(inCurrency("$ a year")).toBe("$ a year");
    expect(inCurrency("$ a year", "INR")).toBe("INR a year");
    expect(inCurrency("lives", "INR")).toBe("lives");
  });

  it("shows a definition without the marks around its symbols", () =>{
    expect(prose("at the end of month `t`")).toBe("at the end of month t");
    expect(prose(undefined)).toBe("");
  });
});
