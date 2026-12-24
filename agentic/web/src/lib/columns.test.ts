import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { unitName } from "./format";
import { columnLabel, readable, variableHint } from "./names";

const cases = JSON.parse(readFileSync("../../tests/outputs/label_cases.json", "utf8")) as Record<"columns" | "words", Record<string, string>>;

it("gives result columns the engine's plain names", () => {
  for (const [name, label] of Object.entries(cases.columns)) expect(columnLabel(name), name).toBe(label);
  for (const [name, label] of Object.entries(cases.words)) expect(readable(name), name).toBe(label);
});

it("marks the variable behind a name, in capitals", () => {
  expect(variableHint("mcev_ifrs_bel_BE")).toBe("Variable: MCEV_IFRS_BEL_BE");
});

it("writes amounts in $", () => {
  expect(["currency", "lives", "basis_points"].map((unit) => unitName(unit))).toEqual(["$", "Lives", "Basis points"]);
  expect(unitName("currency", "INR")).toBe("INR");
});
