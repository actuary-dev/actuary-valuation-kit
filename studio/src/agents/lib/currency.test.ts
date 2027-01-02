import { expect, it } from "vitest";
import type { RunDescription } from "@/agents/types";
import { currencyOf } from "./currency";

const run = (currencies: RunDescription["currencies"]) =>
  ({ products: ["TERM", "PARTICIPATING"], currencies }) as unknown as RunDescription;
const mixed = run({ Base: { TERM: "GBP", PARTICIPATING: "INR" }, other: { TERM: "USD" } });

it("names both currencies of a run whose products differ", () => {
  expect(currencyOf([mixed])).toBe("GBP (Term), INR (Participating)");
});

it("takes a figure's own product and case", () => {
  expect(currencyOf([mixed], [{ filters: { product: "PARTICIPATING", case: "Base" } }])).toBe("INR");
  expect(currencyOf([mixed], [{ filters: { product: "TERM", case: "other" } }])).toBe("USD");
  expect(currencyOf([mixed], [{ filters: { product: "PARTICIPATING", case: "other" } }])).toBe("INR");
});

it("reads as $ when nothing is recorded, and as nothing until the run is read", () => {
  expect(currencyOf([run(undefined)])).toBe("$");
  expect(currencyOf([run({ Base: { TERM: null, PARTICIPATING: null } })])).toBe("$");
  expect(currencyOf([mixed, undefined])).toBeUndefined();
});
