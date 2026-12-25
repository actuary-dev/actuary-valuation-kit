import { useQuery } from "@tanstack/react-query";
import { useConnection } from "@/store/connection";
import { download } from "@/lib/format";
import type { Capability } from "@/lib/capabilities";
import { active } from "@/lib/status";
import type {
  ColumnSummary,
  Description,
  Health,
  Job,
  PolicyComparison,
  PolicyIds,
  RunPair,
  ProductInfo,
  RunDetail,
  RunFileInfo,
  RunMeta,
  TablePage,
  Workspace,
} from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

function detail(body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const value = (body as { detail: unknown }).detail;
    if (typeof value === "string") return value;
    if (Array.isArray(value))
      return value
        .map((item) => {
          const entry = item as { loc?: unknown[]; msg?: string };
          return `${(entry.loc ?? []).slice(1).join(", ").replaceAll("_", " ")}: ${(entry.msg ?? "").replace(/^Input should be/, "this should be")}. Correct it and try again`;
        })
        .join("; ");
  }
  return "The studio gave no reason. Try again. If it fails again, close the studio and start it again: your work is kept.";
}

/** No answer at all, as opposed to a refusal: the request may be repeated later. */
export const OFFLINE = 0;

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const connection = useConnection.getState();
  let response: Response;
  let text: string;
  try {
    response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
    text = await response.text();
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    connection.silent();
    throw new ApiError("The studio is not answering. Check that it is still running, then try again.", OFFLINE);
  }
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    // Only a proxy in front of a stopped studio answers without JSON.
    connection.silent();
    throw new ApiError("The studio is not answering. Check that it is still running, then try again.", OFFLINE);
  }
  if (response.status === 401) connection.locked();
  else connection.answered();
  if (!response.ok) throw new ApiError(detail(body), response.status);
  return body as T;
}

/** A file the studio makes on request, given to the browser under this name. */
export async function fetchFile(path: string, name: string): Promise<void> {
  const response = await fetch(path).catch(() => {
    throw new ApiError("The studio is not answering. Check that it is still running, then try again.", OFFLINE);
  });
  if (!response.ok) throw new ApiError(detail(await response.json().catch(() => null)), response.status);
  download(name, await response.blob());
}

/** The figures and tables of a run as one Excel workbook. */
export const exportRun = (id: string, name: string) => fetchFile(`/api/runs/${id}/workbook`, `${name.replace(/[\\/:*?"<>|]+/g, " ")}.xlsx`);

export const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) });

export function qs(params: Record<string, string | number | boolean | string[] | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => search.append(key, item));
    else search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

// Queries ---------------------------------------------------------------------------------

export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: () => request<Health>("/api/health"), staleTime: 60_000 });

export const useCatalog = () =>
  useQuery({
    queryKey: ["catalog"],
    queryFn: () => request<{ products: ProductInfo[] }>("/api/catalog"),
    staleTime: Infinity,
    select: (data) => Object.fromEntries(data.products.map((p) => [p.code, p])) as Record<string, ProductInfo>,
  });

/** What the engine says each product supports, one row per product, run mode and basis. */
export const useCapabilities = () =>
  useQuery({ queryKey: ["capabilities"], queryFn: () => request<{ capabilities: Capability[] }>("/api/capabilities"), staleTime: Infinity, select: (data) => data.capabilities });

export const useWorkspaces = () =>
  useQuery({ queryKey: ["workspaces"], queryFn: () => request<{ workspaces: Workspace[] }>("/api/workspaces") });

export const useRunFiles = (workspace: string | null) =>
  useQuery({
    queryKey: ["runfiles", workspace],
    queryFn: () => request<{ workspace: Workspace; run_files: RunFileInfo[] }>(`/api/workspaces/${workspace}/runfiles`),
    enabled: !!workspace,
  });

export const useDescription = (workspace: string | null, file: string | null) =>
  useQuery({
    queryKey: ["describe", workspace, file],
    queryFn: () => request<Description>(`/api/workspaces/${workspace}/describe${qs({ file })}`),
    enabled: !!workspace && !!file,
    staleTime: 30_000,
  });

export interface TableQuery {
  offset?: number;
  limit?: number;
  q?: string;
  sort?: string | null;
  desc?: boolean;
  filters?: [string, string][];
}

export const useInputTable = (workspace: string | null, file: string | null, name: string | null, query: TableQuery = {}) =>
  useQuery({
    queryKey: ["table", workspace, file, name, query],
    queryFn: () =>
      request<TablePage>(
        `/api/workspaces/${workspace}/table${qs({
          file,
          name,
          offset: query.offset,
          limit: query.limit,
          q: query.q,
          sort: query.sort,
          desc: query.desc,
          column: query.filters?.map((f) => f[0]),
          value: query.filters?.map((f) => f[1]),
        })}`,
      ),
    enabled: !!workspace && !!file && !!name,
    staleTime: 30_000,
    placeholderData: (previous) => previous,
  });

export const usePolicySummary = (workspace: string | null, file: string | null, name: string | null) =>
  useQuery({
    queryKey: ["policy-summary", workspace, file, name],
    queryFn: () => request<{ rows: number; columns: ColumnSummary[] }>(`/api/workspaces/${workspace}/policy-summary${qs({ file, name })}`),
    enabled: !!workspace && !!file && !!name,
    staleTime: 60_000,
  });

export const useAnalysisFile = (workspace: string | null, path: string | null) =>
  useQuery({
    queryKey: ["file", workspace, path],
    queryFn: () => request<TablePage>(`/api/workspaces/${workspace}/file${qs({ path })}`),
    enabled: !!workspace && !!path,
    staleTime: 30_000,
  });

/** Every policy a search and filters keep, over the whole table; with `sample`, the first ones. */
export const matchingPolicies = (workspace: string, file: string, name: string, query: TableQuery, sample?: number) =>
  request<PolicyIds>(
    `/api/workspaces/${workspace}/policy-ids${qs({
      file,
      name,
      q: query.q,
      column: query.filters?.map((f) => f[0]),
      value: query.filters?.map((f) => f[1]),
      sample,
    })}`,
  );

export const useRuns = () =>
  useQuery({
    queryKey: ["runs"],
    queryFn: () => request<{ runs: RunMeta[] }>("/api/runs"),
    refetchInterval: (query) => (query.state.data?.runs.some((r) => active(r.status)) ? 1500 : 10_000),
  });

export const useRun = (id: string | null) =>
  useQuery({
    queryKey: ["run", id],
    queryFn: () => request<RunDetail>(`/api/runs/${id}`),
    enabled: !!id,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return false;
      return active(data.run.status) || data.audits.some((a) => active(a.status)) ? 1500 : false;
    },
  });

/** Whether the studio answered with no, so that asking the same again is no use. */
export const refused = (error: unknown) => error instanceof ApiError && error.status !== OFFLINE;

export const useJob = (id: string | null) =>
  useQuery({
    queryKey: ["job", id],
    queryFn: () => request<Job>(`/api/jobs/${id}`),
    enabled: !!id,
    refetchInterval: (query) => (refused(query.state.error) ? false : active(query.state.data?.status) || !query.state.data ? 1000 : false),
  });

export const useOutput = (run: string | null, path: string | null, query: TableQuery & { columns?: string[] } = {}) =>
  useQuery({
    queryKey: ["output", run, path, query],
    queryFn: () =>
      request<TablePage & { text?: string }>(
        `/api/runs/${run}/output${qs({
          path,
          offset: query.offset,
          limit: query.limit,
          q: query.q,
          sort: query.sort,
          desc: query.desc,
          columns: query.columns,
          column: query.filters?.map((f) => f[0]),
          value: query.filters?.map((f) => f[1]),
        })}`,
      ),
    enabled: !!run && !!path,
    placeholderData: (previous) => previous,
    staleTime: Infinity,
  });

export const useSeries = (run: string | null, path: string | null, columns: string[], scenario?: string) =>
  useQuery({
    queryKey: ["series", run, path, columns, scenario],
    queryFn: () => request<Record<string, (number | string | null)[]>>(`/api/runs/${run}/series${qs({ path, columns, scenario })}`),
    enabled: !!run && !!path && columns.length > 0,
    staleTime: Infinity,
  });

/** `pair` is the digest the comparison was opened with: the studio refuses another pair of runs. */
export const useMovers = (run: string, other: string, path: string | undefined, column: string, scenario?: string, pair?: string | null, other_path?: string) =>
  useQuery({
    queryKey: ["movers", run, other, path, column, scenario, pair, other_path],
    queryFn: () => request<PolicyComparison>(`/api/runs/${run}/movers${qs({ other, path, column, scenario, pair, other_path, headline: "true" })}`),
    enabled: !!path && !!column,
    retry: false,
    staleTime: Infinity,
  });

export const usePair = (run: string, other: string) =>
  useQuery({
    queryKey: ["pair", run, other],
    queryFn: () => request<RunPair>(`/api/runs/${run}/pair${qs({ other })}`),
    retry: false,
    staleTime: Infinity,
  });
