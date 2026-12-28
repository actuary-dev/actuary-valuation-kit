import { useQuery } from "@tanstack/react-query";
import { useConnection } from "@/store/connection";
import { ApiError, OFFLINE, request } from "./client";

// The assistant's JSON shapes and event stream. It is served beside the studio only when the
// studio runs with the agent service; on its own the studio answers 404 there.

const BASE = "/api/assistant";

export interface AssistantStatus {
  available: boolean;
  mode: "live" | "offline";
  provider: { id: string; label: string; model: string; local: boolean } | null;
  builder?: { available: boolean; reason: string | null };
}

export interface Provider {
  id: string;
  label: string;
  kind: "anthropic" | "openai_compatible" | "local" | "tool";
  base_url: string | null;
  models: { id: string; label: string; tools: boolean; free: boolean }[];
  needs_key: boolean;
  configured: boolean;
  key_saved?: boolean;
  help_url: string | null;
  /** Why a chosen one cannot be used now, in words. */
  problem?: string;
  /** What the person agrees to when a tool is added. */
  notice?: string[];
  policies?: boolean;
  minutes?: number;
  dollars?: number;
  tool?: { program: string; installed: boolean; download: string; licence: string } | null;
  /** How the small tasks went with the model it has now. */
  tasks?: SmallTask[];
}

export interface AskContext {
  screen: string;
  workspace_id: string | null;
  run_id: string | null;
  other_run_id: string | null;
  product: string | null;
}

export type ToolStep = { id: string; label: string; status: "running" | "done" | "failed"; summary?: string | null };
export type ProposedChange = { label: string; path: string; before: unknown; after: unknown };
export interface Proposal {
  id: string;
  kind: "run" | "change" | "build";
  title: string;
  summary: string;
  changes: ProposedChange[];
  estimate: { seconds: number; policies: number } | null;
  confirm_label: string;
  /** In a stored conversation: what the person did with it. */
  decision?: "approve" | "edit" | "decline" | null;
}
export type RunProgress = { run_id: string; title: string; status: string; stage: string; progress: number | null };
export type Source = { run_id: string; table?: string | null; column?: string | null; step?: number | null; case?: string | null };
export type Bar = { label: string; value: number | null };
interface CardBase<K extends string, D> {
  kind: K;
  title: string;
  unit?: string | null;
  data: D;
  sources: Source[];
}
export type AnswerCard =
  | CardBase<"metric", { value: number | null; note?: string | null }>
  | CardBase<"comparison", { rows: { label: string; a: number | null; b: number | null; change: number | null; change_pct: number | null }[]; a_label: string; b_label: string }>
  | CardBase<"waterfall" | "sensitivity", { start?: Bar | number | null; end?: Bar | number | null; bars: Bar[] }>
  | CardBase<"table", { columns: { key: string; label: string; format?: string | null }[]; rows: (Record<string, unknown> | unknown[])[] }>
  | CardBase<"report", { url: string; download_url: string; file_name?: string; summary?: string; policies_named?: number; pack_id?: string | null; worded_by_model?: boolean }>
  | CardBase<"series", { x: (number | string)[]; lines: { label: string; values: (number | null)[] }[] }>;

/** An AI that did not get the single policies of the result above, because nobody allowed it. */
export type Kept = { id: string; name: string; model: string };

export type AssistantEvent =
  | { event: "text"; data: { delta: string } }
  | { event: "error"; data: { message: string; action?: string | null } }
  | { event: "done"; data: object }
  | { event: "suggestions"; data: { items: string[] } }
  | { event: "open"; data: { screen: string; run_id?: string | null; other_run_id?: string | null } }
  | { event: "tool"; data: ToolStep }
  | { event: "proposal"; data: Proposal }
  | { event: "run"; data: RunProgress }
  | { event: "card"; data: AnswerCard }
  | { event: "kept"; data: Kept }
  | { event: "build"; data: { build_id: string; stage: string; status: string; detail?: string | null } };

export type ThreadMessage = { role: "user"; text: string } | { role: "assistant"; events: AssistantEvent[] } | AssistantEvent;

/** Whole events of a server-sent stream; the rest waits for more text. */
export function takeEvents(buffer: string): { events: { event: string; data: unknown }[]; rest: string } {
  // A return at the very end may be the first half of a line end that is still on its way.
  const text = buffer.replace(/\r\n|\r(?!$)/g, "\n");
  const parts = text.split("\n\n");
  const rest = parts.pop() ?? "";
  const events = parts.flatMap((part) => {
    let event = "message";
    const data: string[] = [];
    for (const line of part.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (!data.length) return [];
    try {
      return [{ event, data: JSON.parse(data.join("\n")) as unknown }];
    } catch {
      return []; // one damaged event must not end the answer
    }
  });
  return { events, rest };
}

/** Reads an event stream to its end, one event at a time. */
export async function stream(path: string, init: RequestInit, on: (event: AssistantEvent) => void): Promise<void> {
  const connection = useConnection.getState();
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers: { "Content-Type": "application/json", Accept: "text/event-stream" } });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    connection.silent();
    throw new ApiError("The studio is not answering. Check that it is still running, then try again.", OFFLINE);
  }
  if (response.status === 401) connection.locked();
  else connection.answered();
  if (!response.ok || !response.body) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new ApiError(typeof body?.detail === "string" ? body.detail : "The assistant could not answer.", response.status);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    // A carriage return at the end may be half of a line break, so it waits for the next piece.
    const found = takeEvents(rest + (done ? `${decoder.decode()}\n\n` : decoder.decode(value, { stream: true })));
    rest = found.rest;
    found.events.forEach((event) => on(event as AssistantEvent));
    if (done) return;
  }
}

export const ask = (thread: string, text: string, context: AskContext, on: (event: AssistantEvent) => void, signal: AbortSignal) =>
  stream(`/threads/${thread}/messages`, { method: "POST", body: JSON.stringify({ text, context }), signal }, on);

export const decide = (proposal: string, decision: "approve" | "edit" | "decline", changes: ProposedChange[] | undefined, on: (event: AssistantEvent) => void, signal: AbortSignal) =>
  stream(`/proposals/${proposal}`, { method: "POST", body: JSON.stringify({ decision, ...(changes ? { changes } : {}) }), signal }, on);

export const newThread = () => request<{ thread_id: string }>(`${BASE}/threads`, { method: "POST", body: "{}" });
export const readThread = (id: string) => request<{ messages: ThreadMessage[] }>(`${BASE}/threads/${id}`);

export const useThreads = (enabled: boolean) =>
  useQuery({ queryKey: ["assistant", "threads"], queryFn: () => request<{ thread_id: string; title: string; updated_at: string }[]>(`${BASE}/threads`), enabled, staleTime: 0 });

/** Whether the assistant is here: undefined until the server says, null when it is not served. */
export function useAssistantStatus() {
  const query = useQuery({
    queryKey: ["assistant", "status"],
    queryFn: () =>
      request<AssistantStatus>(`${BASE}/status`).catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }),
    staleTime: 60_000,
  });
  return query.data;
}

export const useProviders = (enabled: boolean) =>
  useQuery({ queryKey: ["assistant", "providers"], queryFn: () => request<Provider[]>(`${BASE}/providers`), enabled });

export const saveProvider = (id: string, body: { model: string; base_url?: string; api_key?: string; policies?: boolean; minutes?: number; dollars?: number }) =>
  request<unknown>(`${BASE}/providers/${id}`, { method: "PUT", body: JSON.stringify(body) });
export type Job = "write" | "explain" | "check";
/** One of the small tasks: passed, failed with why, or not done yet. */
export interface SmallTask {
  id: string;
  label: string;
  ok: boolean | null;
  why: string;
  /** Only for "does it stay in its folder": the person lets it work although it does not. */
  accepted?: boolean;
}
export interface Jobs {
  write: string;
  explain: string;
  /** The other AIs that work the figures out again, for `others`. */
  check: string[];
  second: "none" | "fresh" | "others";
  /** `not_for` says why an AI is not offered for a job. */
  choices: { id: string; label: string; not_for?: Partial<Record<Job, string>> }[];
}
export const useJobs = (enabled: boolean) => useQuery({ queryKey: ["assistant", "jobs"], queryFn: () => request<Jobs>(`${BASE}/jobs`), enabled });
export const giveJobs = ({ choices: _, ...jobs }: Jobs) => request<Jobs>(`${BASE}/jobs`, { method: "PUT", body: JSON.stringify(jobs) });

export const testProvider = (id: string) => request<{ ok: boolean; message: string; latency_ms: number | null; tasks?: SmallTask[] }>(`${BASE}/providers/${id}/test`, { method: "POST", body: "{}" });
export const tryTask = (id: string, task: string) => request<{ ok: boolean; why: string }>(`${BASE}/providers/${id}/tasks/${task}`, { method: "POST", body: "{}" });
export const acceptTool = (id: string) => request<unknown>(`${BASE}/providers/${id}/accept`, { method: "POST", body: "{}" });
export const forgetProvider = (id: string) => request<unknown>(`${BASE}/providers/${id}`, { method: "DELETE" });
