import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import type { StatusKey } from "@/lib/status";
import { known, useSaved, type Saved } from "@/store/studio";
import { post, qs, request } from "./client";
import type { Change, Job, RunMeta, Setup } from "./types";

// The studio's frozen scopes (src/avk/ui/studio/scopes.py): one checked specification with a
// digest, which a run, a rerun and a submitted job all use.

export interface ScopeInput {
  sha256: string;
  format: string | null;
  role: string;
}

/** What the engine will value, without its settings. */
export interface ScopeBody {
  run_type: string;
  products: string[];
  valuation_date: string;
  projection_term: number;
  currency: string | null;
  currencies: Record<string, string | null>;
  bases: Record<string, string[]>;
  policies: Record<string, number>;
  paths: Record<string, { count: number; measure: string; sha256: string }>;
  cases: string[];
  stresses: string[];
  inputs: Record<string, ScopeInput>;
  /** What a case values instead of the base; a case that uses every base input is left out. */
  case_inputs: Record<string, { inputs: Record<string, ScopeInput>; policies: Record<string, number>; currencies: Record<string, string | null> }>;
  outputs: { per_policy_month: boolean; aggregate_only: boolean; scenario_summary: boolean };
  build: { build_id: string; version: string; source_sha256: string };
}

export interface Approval {
  digest: string;
  /** As typed, possibly empty: the studio does not verify who it is. */
  by: string;
  at: string;
}

export interface RunScope {
  id: string;
  state: "checking" | "ready" | "failed" | "interrupted";
  stage: string;
  workspace: string;
  run_file: string;
  label: string;
  created: string;
  changes: Change[];
  digest: string | null;
  scope: ScopeBody | null;
  summaries: string[];
  notes: string[];
  work: { policies: number; months: number; projections: number; policy_months: number; detail_rows: number } | null;
  timing: { low: number; high: number; run: string; label: string; seconds: number; policy_months: number } | null;
  approval: Approval | null;
  /** Why the check no longer describes what is on screen; empty while it does. */
  stale: string[];
  error: string;
}

export const scopeKey = (workspace: string | null, runFile: string | null) => ["scope", workspace, runFile];

/** The current check of a run file, looked at again whenever the stored draft changes. */
export function useRunScope(workspace: string | null, runFile: string | null) {
  const saved = useSaved();
  const query = useQuery({
    queryKey: scopeKey(workspace, runFile),
    queryFn: () => request<{ scope: RunScope | null }>(`/api/scopes${qs({ workspace, file: runFile })}`),
    enabled: !!workspace && !!runFile && known(saved),
    refetchInterval: (q) => (q.state.data?.scope?.state === "checking" ? 700 : false),
    refetchOnWindowFocus: true,
    retry: false,
  });
  const { refetch } = query;
  const revision = saved?.state === "saved" ? saved.revision : null;
  useEffect(() => {
    if (revision !== null) void refetch();
  }, [revision, refetch]);
  return query;
}

/** Whether a check still describes the edits on screen and can be approved or started. */
export const usable = (scope: RunScope | null | undefined): scope is RunScope & { digest: string; scope: ScopeBody } =>
  !!scope && scope.state === "ready" && scope.stale.length === 0;

/** Where the run being set up stands, in the words every screen uses for it (lib/status.ts):
 *
 *   unchecked -> checking -> checked -> approved
 *   checking  -> uncheckable | halted              the check failed, or the studio stopped
 *   any       -> changed                           the setup or an input was edited since
 *
 * While the edits on screen are not stored the check cannot be compared with them. */
export function scopeStatus(scope: RunScope | null | undefined, saved: Saved | undefined): StatusKey {
  if (!scope) return "unchecked";
  if (scope.state === "checking") return "checking";
  if (scope.stale.length) return "changed";
  if (scope.state === "failed") return "uncheckable";
  if (scope.state === "interrupted") return "halted";
  if (saved?.state === "saved") return scope.approval ? "approved" : "checked";
  return saved?.state === "refused" || saved?.state === "conflict" ? "unsaved" : "saving";
}

export const freezeScope = (setup: Setup) => post<RunScope>("/api/scopes", { setup });
export const approveScope = (id: string, digest: string, by: string, setup: Setup) => post<RunScope>(`/api/scopes/${id}/approve`, { digest, by, setup });
export const runScope = (scope: string, digest: string, setup: Setup) => post<{ run: RunMeta; job: Job }>("/api/runs", { scope, digest, setup });
export const rerun = (run: string) => post<{ run: RunMeta; job: Job }>(`/api/runs/${run}/rerun`, {});
export const submitScope = (id: string, body: { digest: string; setup: Setup; mode: string; basis: string | null; store: string; register: string }) =>
  post<{ job_id: string | null; message: string; digest: string }>(`/api/scopes/${id}/submit`, body);

/** The first characters of a digest, enough to tell two scopes apart on screen. */
export const short = (digest: string | null | undefined) => (digest ? digest.slice(0, 12) : "");
