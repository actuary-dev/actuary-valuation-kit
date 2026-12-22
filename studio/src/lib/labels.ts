// Readable names for AVK's identifiers, with the vocabulary of the replica workbook
// (src/avk/replication/labels.py; labels.test.ts keeps the two in step). The identifier stays
// beside or behind every readable name, so a label is there to be read, never to be cited.

const BASES: Record<string, string> = { reserving: "Reserving", be: "Best estimate", mc: "Market consistent" };

/** Names too short to expand word by word. */
export const WHOLE_NAMES: Record<string, string> = {
  q: "Mortality in the month",
  w: "Lapse in the month",
  bel: "Best estimate liability",
  bel_pp: "Best estimate liability per policy",
  csm: "Contractual service margin",
  coc: "Cost of capital",
  fcc: "Frictional cost of capital",
  pvfp: "Present value of future profits",
};

export const WORDS: Record<string, string> = {
  acq: "acquisition",
  avk: "AVK",
  be: "best estimate",
  bel: "BEL",
  cf: "cash flow",
  coc: "cost of capital",
  crnhr: "CRNHR",
  csm: "CSM",
  disc: "discounted",
  dyn: "dynamic",
  emr: "EMR",
  fcc: "FCC",
  fcf: "FCF",
  gsv: "GSV",
  i17: "IFRS 17",
  ifrs: "IFRS",
  ifrs17: "IFRS 17",
  lrc: "LRC",
  mc: "market consistent",
  mcev: "MCEV",
  mult: "multiple",
  nf: "non-financial",
  nh: "non-hedgeable",
  ph: "policyholder",
  pp: "per policy",
  pup: "paid-up",
  pv: "PV",
  pvfp: "PVFP",
  ra: "RA",
  reins: "reinsurance",
  res: "reserve",
  rsm: "required margin",
  sa: "sum assured",
  sar: "sum at risk",
  sh: "shareholder",
  sm: "solvency margin",
  ssv: "SSV",
  sv: "surrender value",
  tvog: "TVOG",
  vif: "VIF",
  vnb: "VNB",
};

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** A basis code as a reader says it: `be` is Best estimate. */
export const basisLabel = (basis: string) => BASES[basis.toLowerCase()] ?? sentence(basis.replace(/_/g, " "));

const PRODUCTS: Record<string, string> = {
  NONPAR_SAVINGS: "Non-participating savings",
  UNIT_LINKED: "Unit-linked",
};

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
  return `${productLabel(SHORT[product] ?? product)} ${/^[A-Z][a-z]/.test(what) ? what.charAt(0).toLowerCase() + what.slice(1) : what}`;
}

/** A case of a run. The engine names the single case of some run types after the type. */
export const caseLabel = (name: string) => ({ StressCapital: "Stress capital", IFRS17: "IFRS 17" })[name] ?? name.replace(/_/g, " ");

/** An AVK identifier as words: `reins_premiums` is Reinsurance premiums. */
export function readable(name: string): string {
  if (name in WHOLE_NAMES) return WHOLE_NAMES[name];
  const words = name.split(/[_\s]+/).filter(Boolean);
  if (words.length > 1 && words.at(-1)!.toLowerCase() === "if") words.splice(-1, 1, "in", "force");
  if (words.length > 1 && words[0] === "as") words.splice(0, 1, "asset", "share");
  const upper = (word: string) => word === word.toUpperCase() && word !== word.toLowerCase();
  return sentence(words.map((word) => WORDS[word.toLowerCase()] ?? (upper(word) ? word : word.toLowerCase())).join(" "));
}

/** An output column as a reader says it, with its basis:
 * `cashflows_gross_reserve_pp_reserving` is Gross reserve per policy · Reserving. */
export function columnLabel(name: string): string {
  const basis = name.match(/_(reserving|BE|MC|mc|be)$/)?.[1];
  const core = (basis ? name.slice(0, -basis.length - 1) : name).replace(/^(cashflows|decrements|MCEV|IFRS17)_/, "");
  const text = readable(core);
  if (!basis) return text;
  const label = basisLabel(basis);
  return text.startsWith(label) ? text : `${text} · ${label}`;
}

const OUTPUTS: Record<string, string> = {
  aggregate: "Totals by step",
  seriatim: "Policy results",
  policy_month: "Results by policy month",
  ifrs17_group: "IFRS 17 groups",
  ifrs17_policy: "IFRS 17 policies",
  impact: "Case impacts",
  rollforward: "IFRS 17 roll-forward",
};

/** An output file by what it holds: `TERM_Base_aggregate_output.csv` is Totals by step · Base. */
export function outputLabel(file: { kind: string; path: string; case?: string | null }): string {
  const what = OUTPUTS[file.kind] ?? readable(file.path.split("/").at(-1)!.replace(/\.[^.]+$/, ""));
  const folder = file.path.split("/").slice(0, -1).join(" / ");
  return [what, file.case && caseLabel(file.case), folder && folder !== file.case ? folder : ""].filter(Boolean).join(" · ");
}
