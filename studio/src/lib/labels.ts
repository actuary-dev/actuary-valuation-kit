// Names a reader sees in Studio. Result columns and settings take theirs from the engine's
// vocabulary (columns.ts); products, input tables, cases and files are named here. The name
// in the files is a variable: it shows on hover only, in capitals (variableHint).
import book from "../../../src/avk/outputs/labels.json";
import { inside, readable } from "./columns";

export { columnLabel, inCurrency, inside, prose, readable, variableHint } from "./columns";

const BASES: Record<string, string> = { reserving: "Reserving", be: "Best estimate", mc: "Market consistent" };
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** A basis code as a reader says it: `be` is Best estimate. */
export const basisLabel = (basis: string) => BASES[basis.toLowerCase()] ?? sentence(basis.replace(/_/g, " "));

/** The bases to choose from, each with its plain name. */
export const BASIS_OPTIONS = Object.entries(BASES).sort(([a], [b]) => Number(b === "be") - Number(a === "be"));

/** The engine's one-line summary of a product, whose text also stands in the run's record:
 * `TERM: 200 policies; bases reserving, be` is Term: 200 policies; bases reserving, best estimate. */
export function summaryText(line: string): string {
  const found = /^([A-Z][A-Z0-9_]*): (\d+ policies; .*)$/.exec(line);
  if (!found) return line;
  return `${productLabel(found[1])}: ${found[2].replace(/\bbases ([^;]+)/, (_, bases: string) => `bases ${bases.split(", ").map((b) => basisLabel(b).toLowerCase()).join(", ")}`)}`;
}

/** A formula component as a reader says it: `LivesAndExits` is Lives and exits. */
export const componentLabel = (name: string) => readable(name.replace(/([a-z0-9])(?=[A-Z])/g, "$1_"));

const PRODUCTS: Record<string, string> = book.products;

/** A product code as a reader says it: `CREDIT_LIFE` is Credit life. */
export const productLabel = (code: string) => PRODUCTS[code.toUpperCase()] ?? sentence(code.replace(/_/g, " ").toLowerCase());

// Input tables end with the product they belong to, some of them shortened.
const TABLE_PRODUCTS = ["accidental_death", "critical_illness", "credit_life", "deferred_annuity", "immediate_annuity", "disability", "nonpar_savings", "universal_life", "par", "term", "ul", "rider"];
const SHORT: Record<string, string> = { par: "PARTICIPATING", ul: "UNIT_LINKED" };

/** An input table as a reader says it: `lapse_rates_term` is Term lapse rates. */
export function tableLabel(name: string): string {
  const product = TABLE_PRODUCTS.find((item) => name.endsWith(`_${item}`));
  if (!product) return readable(name);
  const what = readable(name.slice(0, -product.length - 1));
  return `${productLabel(SHORT[product] ?? product)} ${inside(what)}`;
}

/** A case of a run. The engine names the single case of some run types after the type. */
export const caseLabel = (name: string) => ({ StressCapital: "Stress capital", IFRS17: "IFRS 17" })[name] ?? name.replace(/_/g, " ").replace(/^[a-z](?=[a-z])/, (c) => c.toUpperCase());

const OUTPUTS: Record<string, string> = {
  aggregate: "Totals by month",
  seriatim: "Policy results",
  policy_month: "Results by policy month",
  ifrs17_group: "IFRS 17 groups",
  ifrs17_policy: "IFRS 17 policies",
  impact: "Case impacts",
  rollforward: "IFRS 17 roll-forward",
};

/** An output file by what it holds: `TERM_Base_aggregate_output.csv` is Totals by month · Base. */
export function outputLabel(file: { kind: string; path: string; case?: string | null }): string {
  const policy = /^(.+)_reserve_by_policy\.csv$/i.exec(file.path);
  if (policy) return `${readable("reserve_by_policy")} · ${productLabel(policy[1])}`;
  const what = OUTPUTS[file.kind] ?? readable(file.path.split("/").at(-1)!.replace(/\.[^.]+$/, ""));
  const folder = file.path.split("/").slice(0, -1).join(" / ");
  return [what, file.case && caseLabel(file.case), folder && folder !== file.case ? folder : ""].filter(Boolean).join(" · ");
}
