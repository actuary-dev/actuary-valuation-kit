/** The currency of a run's amounts, as the run recorded it. Evidence is sealed, so it is looked up by run. */
import { useQueries } from "@tanstack/react-query";
import { useApi } from "@/api/provider";
import type { EvidenceItem, RunDescription } from "@/api/types";
import { productName } from "./format";

/** Shown for the unit while a run is not read: no sign is better than a wrong one. */
export const unknownCurrency = "Amount";
export const axisNote = "The axis does not include zero.";
export const scaleNote = (currency?: string) => currency ? `Values in ${currency} millions.` : "Values in millions.";

type Amount = Pick<EvidenceItem, "filters">;
const filter = (item: Amount, name: string) => item.filters?.[name] ?? item.filters?.[name[0].toUpperCase() + name.slice(1)];

/** The currency the runs record, "$" when they record none, each one named when they differ, and
 *  undefined until every run is read. `items` narrow it to their products and cases. */
export function currencyOf(runs: readonly (RunDescription | undefined)[], items: readonly Amount[] = [{}]): string | undefined {
  const found = new Map<string, Set<string>>();
  for (const run of runs) {
    if (!run) return undefined;
    for (const item of items) {
      const base = run.currencies?.Base ?? {};
      const held = { ...base, ...run.currencies?.[filter(item, "case") ?? "Base"] };
      const product = filter(item, "product");
      const products = product && product in held ? [product] : run.products;
      for (const code of products) {
        const currency = held[code] ?? "$";
        found.set(currency, (found.get(currency) ?? new Set()).add(productName(code)));
      }
    }
  }
  if (found.size < 2) return found.keys().next().value ?? "$";
  // One product in two currencies: two runs, or two cases. The products say nothing more then.
  const products = [...found.values()].flatMap((names) => [...names]);
  const apart = new Set(products).size === products.length;
  return [...found].map(([currency, names]) => apart ? `${currency} (${[...names].join(", ")})` : currency).join(apart ? ", " : " and ");
}

/** The currency of stored figures; undefined until their runs are read, or when one cannot be. */
export function useCurrency(items: readonly EvidenceItem[]): string | undefined {
  return currencyOf(useRunsOf([...new Set(items.flatMap((item) => item.provenance.run_ids))]), items);
}

/** The currency of one run's product and case; "$" while no run is chosen. */
export function useRunCurrency(run: string, product?: string, caseName = "Base"): string {
  const read = useRunsOf(run ? [run] : []);
  return currencyOf(read, [{ filters: { case: caseName, ...(product && { product }) } }]) ?? unknownCurrency;
}

function useRunsOf(ids: string[]) {
  const { api, identity, mode, canSend } = useApi();
  return useQueries({ queries: ids.map((id) => ({
    queryKey: [mode, identity.user, identity.role, "run", id], queryFn: () => api.run(id), enabled: canSend,
  })) }).map(({ data }) => data);
}
