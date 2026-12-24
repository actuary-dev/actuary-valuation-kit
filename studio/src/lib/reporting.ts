import type { Headline, TablePage } from "@/api/types";

export function statisticLabel(item: Headline) {
  if (item.statistic === "unavailable") return item.reason ?? "Expectation unavailable";
  if (item.statistic === "weighted") return `Weighted mean · ${item.scenarios} paths · ${item.measure?.replaceAll("_", " ")}`;
  return item.measure ? `Single path · ${item.measure.replaceAll("_", " ")}` : "Single path";
}

export function commonPaths(a: TablePage | undefined, b: TablePage | undefined): { paths: string[]; error?: string; unmatched?: number } {
  if (!a || !b) return { paths: [] };
  const keyed = (t: TablePage) => t.all_columns.includes("Scenario");
  if (!keyed(a) && !keyed(b)) return { paths: [] };
  if (!keyed(a) || !keyed(b)) return { paths: [], error: "Only one output has scenario IDs." };
  const valid = (ids?: (string | null)[]): ids is string[] =>
    !!ids?.length && ids.every((id) => typeof id === "string" && id.trim() !== "");
  if (!valid(a.scenarios) || !valid(b.scenarios)) return { paths: [], error: "Missing scenario IDs. Check the aggregate files." };
  const other = new Set(b.scenarios);
  const paths = a.scenarios.filter((id) => other.has(id));
  if (!paths.length) return { paths, error: "These runs have no shared scenario." };
  return { paths, unmatched: a.scenarios.length + b.scenarios.length - 2 * paths.length };
}

const LEAD = [/^TOTAL_CAPITAL$/, /^MCEV_BEL_BE$/, /^CASHFLOWS_RESERVE_BE$/, /LIABILITY.*_BE$/, /BE_RESERVES/, /RESERVE/];

/** The measure a run is read for first: its capital, else its best estimate liability. */
export const leadMeasure = (names: string[]) => LEAD.map((find) => names.find((name) => find.test(name))).find(Boolean) ?? names[0];

type Columns = Record<string, (number | string | null)[]>;

/** Index one selected path per run. Missing rows are gaps, including a missing side of B − A. */
export function projection(a: Columns, names: string[], b?: Columns) {
  const index = (table: Columns) => {
    const steps = table.Projection_Step;
    if (!steps?.length || names.some((name) => table[name]?.length !== steps.length)) return null;
    const positions = new Map<number, number>();
    for (const [i, step] of steps.entries()) {
      if (typeof step !== "number" || !Number.isSafeInteger(step) || positions.has(step)) return null;
      positions.set(step, i);
    }
    return positions;
  };
  const left = index(a);
  const right = b ? index(b) : null;
  if (!left || (b && !right)) return null;
  const observed = [...new Set([...left.keys(), ...(right?.keys() ?? [])])].sort((u, v) => u - v);
  // One null point breaks a line even across a very large missing interval.
  const x: number[] = [];
  for (const step of observed) {
    const previous = x.at(-1);
    if (previous !== undefined && step > previous + 1) x.push(previous + 1);
    x.push(step);
  }
  const align = (table: Columns, positions: Map<number, number>, name: string) => x.map((step) => {
    const i = positions.get(step);
    const v = i === undefined ? null : table[name][i];
    return typeof v === "number" && Number.isFinite(v) ? v : null;
  });
  const series = names.map((name) => align(a, left, name));
  if (b && right) {
    const other = align(b, right, names[0]);
    series.push(other, series[0].map((v, i) => v === null || other[i] === null ? null : other[i] - v));
  }
  return { x, series };
}

/** Which way the headline liability reads. Every product that writes it counts income as positive. */
export const signText = (measure: string, value: number | null) =>
  measure !== "MCEV_BEL_BE" || !value ? "" : value > 0 ? "Above zero: the policies are expected to bring in more than they pay out." : "Below zero: the policies are expected to pay out more than they bring in.";
