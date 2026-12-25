import { useQuery } from "@tanstack/react-query";
import { qs, request } from "./client";

// Where one amount of a completed run comes from (src/avk/ui/studio/traces.py).

export interface TraceTarget {
  run: string;
  product: string;
  case: string;
  measure: string;
  step: number;
  path?: string;
  /** One policy instead of the whole book. */
  policy?: string;
}
/** The largest parts of one figure, or of its change from `other`. */
export interface Weights { reason?: string; policies?: number; total?: number | null; other?: number | null; rows?: { id: string; value: number | null }[] }
export interface TraceComponent { name: string; step: number; output: string | null; amount: number | null; description: string }
export interface TraceTerm { sign: number; output: string; amount: number | null }
export interface TraceEvidence {
  file: string;
  policies: number;
  missing: number;
  total: number | null;
  unresolved: number | null;
  other: number | null;
  rows: Record<string, string | number | null>[];
}
export interface Trace {
  product: string;
  case: string;
  path: string | null;
  measure: string;
  step: number;
  amount: number | null;
  currency: string | null;
  file: string;
  dictionary: Record<string, unknown>;
  formula: string | null;
  expression: string | null;
  description: string | null;
  components: TraceComponent[];
  terms: TraceTerm[];
  terms_sum: number | null;
  terms_gap: number | null;
  tables: { name: string; file: string; sha256: string }[];
  evidence: TraceEvidence | null;
  replica: { run_file: string; policies: string[] } | null;
  notes: string[];
}

export function useTrace(target: TraceTarget | null) {
  return useQuery({
    queryKey: ["trace", target],
    enabled: target !== null,
    retry: false,
    staleTime: Infinity,
    queryFn: () => {
      const { run, ...asked } = target!;
      return request<Trace>(`/api/runs/${run}/trace${qs({ ...asked, path: asked.path || undefined })}`);
    },
  });
}

/** What each policy adds. It can take some seconds for a large book, so it is asked apart. */
export function useWeights(target: TraceTarget | null, against?: TraceTarget) {
  return useQuery({
    queryKey: ["weights", target, against],
    enabled: target !== null,
    retry: false,
    staleTime: Infinity,
    queryFn: () => {
      const { run, product, measure, step, case: of } = target!;
      return request<Weights>(`/api/runs/${run}/weights${qs({ product, measure, step, case: of, other: against?.run, other_case: against?.case })}`);
    },
  });
}
