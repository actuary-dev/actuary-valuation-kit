import { expect, it } from "vitest";
import catalogue from "@/mocks/fixtures/catalogue.json";
import { isValuation } from "./explorer";
import { answerPairs, figureChoice, resolvePair, selectionPayload } from "./selection";
import type { BoundSelection, Run } from "@/api/types";

const [opening, closing] = (catalogue.runs as Run[]).filter(isValuation)
  .filter((run) => run.products[0] === "UNIT_LINKED")
  .sort((a, b) => a.valuation_date.localeCompare(b.valuation_date));
const product = opening.products[0];
const choice = { product, opening: opening.run_id, closing: closing.run_id };
const request = { kind: "run_pair", product, opening_run_id: opening.run_id,
  closing_run_id: closing.run_id, workspace_id: "workspace" } as const;
const bound: BoundSelection = {
  selection: request, opening: { ...opening, fingerprint: opening.spec_sha256 },
  closing: { ...closing, fingerprint: closing.spec_sha256 }, source: "request", digest: "digest",
};

it("preserves the displayed ids and dates in the request even if a bound run is missing", () => {
  const pair = resolvePair(product, [closing], undefined, bound);
  expect(pair.opening).toMatchObject({ run_id: opening.run_id, valuation_date: opening.valuation_date });
  expect(selectionPayload(pair, "workspace")).toEqual({
    ...request, opening_run_id: pair.opening?.run_id, closing_run_id: pair.closing?.run_id,
    opening_fingerprint: bound.opening.fingerprint, closing_fingerprint: bound.closing.fingerprint,
  });
  expect(selectionPayload(pair, "other")).toBeUndefined();
});

it("uses explicit scope, then bound scope, then an unambiguous catalogue pair", () => {
  expect(selectionPayload(resolvePair(product, [opening, closing], null, bound))).toBeUndefined();
  expect(resolvePair(product, [opening, closing], { ...choice, closing: "" }, bound).closing).toBeUndefined();
  expect(selectionPayload(resolvePair(product, [opening, closing], choice), "workspace")).toEqual(request);
  expect(selectionPayload(resolvePair(product, [opening, closing], undefined), "workspace")).toEqual(request);
  expect(resolvePair(product, [opening, closing], undefined, undefined, true).opening).toBeUndefined();
  expect(resolvePair(product, [opening, closing, { ...closing, run_id: "another" }], undefined).opening)
    .toBeUndefined();
  expect(selectionPayload(resolvePair(product, [opening, closing],
    { product, opening: closing.run_id, closing: opening.run_id }))).toBeUndefined();
});

it("sends the fingerprints of the displayed bound runs after a catalogue change", () => {
  const changed = { ...opening, spec_sha256: "changed" };
  const pair = resolvePair(product, [changed, closing], undefined, bound);
  expect(selectionPayload(pair, "workspace")).toMatchObject({
    opening_fingerprint: bound.opening.fingerprint,
    closing_fingerprint: bound.closing.fingerprint,
  });
});

it("uses the figure's pair in valuation order and refuses other figures", () => {
  const ids = [closing.run_id, opening.run_id];
  expect(figureChoice(ids, [opening, closing], product, "ul.total_reserve", "reserving"))
    .toEqual({ ...choice, measure: "ul.total_reserve", basis: "reserving" });
  expect(figureChoice(ids, [opening], product)).toBeUndefined();
  expect(figureChoice([...ids, "another"], [opening, closing], product)).toBeUndefined();
});

it("lists one pair per product when an answer used the latest pairs", () => {
  const roles = (name: string) => ({ [`${name}:opening_valuation`]: `${name}-a`, [`${name}:closing_valuation`]: `${name}-b` });
  const run_ids = { ...roles("TERM"), ...roles("UNIT_LINKED") };
  const shown = answerPairs({ product: null, run_ids, dates: {}, digest: null, source: "latest" });
  expect(shown.map((pair) => [pair.product, pair.opening?.run_id, pair.closing?.run_id])).toEqual([
    ["TERM", "TERM-a", "TERM-b"], ["UNIT_LINKED", "UNIT_LINKED-a", "UNIT_LINKED-b"]]);
  expect(answerPairs({ product: "TERM", run_ids, dates: {}, digest: "d", source: "request" })).toHaveLength(1);
});
