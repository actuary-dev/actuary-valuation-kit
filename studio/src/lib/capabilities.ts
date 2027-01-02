import type { ColumnSummary } from "@/api/types";
import { productLabel } from "./labels";

export interface Capability {
  product: string;
  run_mode: string;
  basis: string | null;
  /** null when the product checks its run types itself, when the run is checked. */
  supported: boolean | null;
}

// The engine names the mode of a capability; a run file names its run type.
const MODES: Record<string, string> = {
  Valuation: "Valuation",
  Sensitivities: "Cases",
  StressCapital: "StressCapital",
  TechnicalProvisions: "StressCapital",
  IFRS17: "IFRS17",
  SolvencyII: "SolvencyII",
  USReserves: "USReserves",
  USAnnuityReserves: "USAnnuityReserves",
};

/** The run types the chosen products do not support, each with the reason. A product that has
 * not declared its support is left to the engine's own check. */
export function unsupportedRunTypes(capabilities: Capability[], products: string[]): Record<string, string> {
  const found: Record<string, string> = {};
  for (const [runType, mode] of Object.entries(MODES)) {
    const without = products.filter((code) => {
      const rows = capabilities.filter((c) => c.product === code && c.run_mode === mode);
      return rows.length > 0 && rows.every((c) => c.supported === false);
    });
    if (without.length) found[runType] = `not available for ${without.map(productLabel).join(", ")}.`;
  }
  return found;
}

/** The products that take a changed case beside the base. One that has not said so is asked. */
export const takeCases = (capabilities: Capability[], products: string[]) => products.filter((code) => !unsupportedRunTypes(capabilities, [code]).Sensitivities);

/** What else the products of a run can be asked for, which this run does not answer. */
export const otherRunTypes = (capabilities: Capability[], products: string[], runType: string): string[] =>
  Object.keys(MODES).filter((type) => type !== runType && type !== "Sensitivities" && MODES[type] !== MODES[runType] && products.some((code) => capabilities.some((c) => c.product === code && c.run_mode === MODES[type] && c.supported !== false)));

type Amount = ColumnSummary & { total: number; minimum: number; maximum: number };

/** Up to two amounts that describe a book of any product: what is insured or held, and what is
 * paid for it. The first column found by these names, in this order, is used. */
export function headlineAmounts(columns: ColumnSummary[]): Amount[] {
  const benefit = [/^sum assured$/i, /sum assured/i, /loan amount/i, /face amount/i, /fund value|account value/i, /annuity|income/i, /benefit/i];
  const premium = [/annuali[sz]ed premium/i, /premium amount/i, /^(single |modal )?premium$/i, /purchase price|premium/i];
  const isAmount = (c: ColumnSummary): c is Amount =>
    typeof c.total === "number" && typeof c.minimum === "number" && typeof c.maximum === "number" && !/term|mode|frequency|date|months|years|rate|status|type|flag|code|option/i.test(c.name);
  return [benefit, premium]
    .map((names) => names.map((name) => columns.find((c) => isAmount(c) && name.test(c.name))).find(Boolean) as Amount | undefined)
    .filter((c): c is Amount => !!c)
    .filter((c, i, all) => all.findIndex((other) => other.name === c.name) === i);
}
