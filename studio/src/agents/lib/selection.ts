import { isValuation } from "@/agents/lib/explorer";
import { productName } from "@/agents/lib/format";
import type { AnswerSelection, BoundSelection, EngineRun, Run, RunSelection } from "@/agents/types";

export type PairChoice = {
  product: string; opening: string; closing: string; measure?: string; basis?: string;
};
type Valuation = Pick<EngineRun, "run_id" | "valuation_date"> & { fingerprint?: string };
type Pair = {
  product: string; opening?: Valuation; closing?: Valuation;
  measure?: string | null; basis?: string | null; workspace?: string | null;
};

export function resolvePair(product: string, valuations: EngineRun[], choice?: PairChoice | null,
  bound?: BoundSelection | null, incomplete = false): Pair {
  if (choice === null) return { product };
  if (choice) {
    const find = (id: string) => valuations.find((run) =>
      run.run_id === id && run.products.includes(choice.product));
    return { ...choice, opening: find(choice.opening), closing: find(choice.closing) };
  }
  if (bound) return {
    product: bound.selection.product, opening: bound.opening, closing: bound.closing,
    workspace: bound.selection.workspace_id, measure: bound.selection.measure, basis: bound.selection.basis,
  };
  const runs = valuations.filter((run) => run.products.includes(product));
  if (incomplete || runs.length !== 2) return { product };
  const [opening, closing] = [...runs].sort((a, b) => a.valuation_date.localeCompare(b.valuation_date));
  return opening.valuation_date === closing.valuation_date ? { product } : { product, opening, closing };
}

/** The valuations of a product, the oldest first. */
export const datedRuns = (product: string, valuations: EngineRun[]) => valuations.filter((run) => run.products.includes(product))
  .sort((a, b) => a.valuation_date.localeCompare(b.valuation_date) || a.created_at.localeCompare(b.created_at));

/** The last two valuations of a product: of two dates when there are two, else the last two that were made. */
export function lastPair(product: string, valuations: EngineRun[]): PairChoice {
  const dated = datedRuns(product, valuations), last = dated.at(-1);
  const before = dated.filter((run) => run.valuation_date < (last?.valuation_date ?? "")).at(-1) ?? dated.at(-2);
  return { product, opening: before?.run_id ?? "", closing: last?.run_id ?? "" };
}

/** Questions that these runs can answer, each with the two valuations it is about. */
export function questionsAbout(runs: Run[]): { text: string; choice: PairChoice }[] {
  const valuations = runs.filter(isValuation);
  return [...new Set(valuations.flatMap((run) => run.products))].slice(0, 2).flatMap((product) => {
    const choice = lastPair(product, valuations), name = productName(product);
    const has = (type: string) => runs.some((run) => run.run_type === type && run.products.includes(product));
    return !choice.opening ? [] : [
      `What is the best-estimate liability of ${name}, and did it change?`,
      ...(has("IFRS17") && has("StressCapital") ? [`How does the IFRS 17 CSM of ${name} compare with its Solvency II SCR?`] : []),
      ...(has("Sensitivities") ? [`Why is the reserve of ${name} less sensitive to a fall in interest rates than to a rise?`] : []),
    ].map((text) => ({ text, choice }));
  });
}

export function selectionPayload(pair: Pair, workspace?: string): RunSelection | undefined {
  const { product, opening, closing, measure, basis } = pair;
  if (!product || !opening || !closing || opening.run_id === closing.run_id ||
      opening.valuation_date > closing.valuation_date ||
      (pair.workspace && workspace && pair.workspace !== workspace)) return;
  return { kind: "run_pair", product, opening_run_id: opening.run_id, closing_run_id: closing.run_id,
    ...(workspace ? { workspace_id: workspace } : {}), ...(measure ? { measure } : {}),
    ...(basis ? { basis } : {}),
    ...(opening.fingerprint ? { opening_fingerprint: opening.fingerprint } : {}),
    ...(closing.fingerprint ? { closing_fingerprint: closing.fingerprint } : {}) };
}

export function figureChoice(ids: string[], valuations: EngineRun[], product: string | undefined,
  measure?: string, basis?: string): PairChoice | undefined {
  const distinct = [...new Set(ids)];
  if (distinct.length !== 2) return;
  const runs = distinct.map((id) => valuations.find((run) => run.run_id === id));
  const [a, b] = runs;
  if (!a || !b || a.products[0] !== b.products[0] ||
      (product && a.products[0] !== product) || a.valuation_date === b.valuation_date) return;
  const [opening, closing] = a.valuation_date < b.valuation_date ? [a, b] : [b, a];
  return { product: a.products[0], opening: opening.run_id, closing: closing.run_id, measure, basis };
}

/** The valuations an answer used: one pair, or one per product when none was selected. */
export function answerPairs(selection: AnswerSelection) {
  const products = selection.product ? [selection.product] :
    [...new Set(Object.keys(selection.run_ids).map((key) => key.split(":")[0]))];
  return products.map((product) => {
    const run = (role: string) => {
      const key = `${product}:${role}_valuation`;
      const id = selection.run_ids[key];
      return id ? { run_id: id, valuation_date: selection.dates[key] } : undefined;
    };
    return { product, opening: run("opening"), closing: run("closing") };
  });
}
