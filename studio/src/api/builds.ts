import { useQuery } from "@tanstack/react-query";
import { request } from "./client";

// The product builder's JSON shapes. It is served with the assistant.

const BASE = "/api/assistant/builds";

export interface BuildSummary {
  build_id: string;
  title?: string | null;
  brief?: string | null;
  stage: string;
  status?: string;
  enabled?: boolean;
  updated_at?: string | null;
  /** What was checked, by whom and when. A finished product always has it. */
  label?: { headline: string; tone: "ok" | "warn" | "neutral"; lines: string[] } | null;
}
export interface Build extends BuildSummary {
  detail?: string | null;
  /** Asked before anything is written; an empty answer takes the usual one. */
  questions?: { question: string; why: string; usual: string }[];
  files: { path: string; added: number; removed: number }[];
  checks: { name: string; status: string; detail?: string | null }[];
  report_md?: string | null;
}

/** The steps every build goes through, in order. A name the studio does not know is shown as sent. */
export const STAGES: [id: string, label: string][] = [
  ["questions", "Questions"],
  ["specification", "Specification"],
  ["code", "Writing it"],
  ["checks", "Static checks"],
  ["compile", "Compiling"],
  ["tests", "Hand calculation"],
  ["second_calculation", "Second calculation"],
  ["comparison", "Comparing"],
  ["report", "Report"],
];
const ENDS: Record<string, string> = { ready: "ready", enabled: "ready", failed: "failed", error: "failed", stopped: "stopped", discarded: "discarded" };

export type Progress = { is: "working" | "waiting" | "ready" | "in use" | "failed" | "stopped" | "discarded"; at: number; label: string };

export function progressOf(build: { stage: string; status?: string; enabled?: boolean }): Progress {
  const end = ENDS[build.stage];
  if (build.enabled) return { is: "in use", at: STAGES.length, label: "In use" };
  if (build.status === "waiting") return { is: "waiting", at: 0, label: "Has questions" };
  if (end === "ready") return { is: "ready", at: STAGES.length, label: "Ready to use" };
  if (end) return { is: end as Progress["is"], at: -1, label: { failed: "Not finished", stopped: "Stopped", discarded: "Discarded" }[end]! };
  const at = STAGES.findIndex(([id]) => id === build.stage);
  return { is: "working", at, label: at >= 0 ? STAGES[at][1] : build.stage.charAt(0).toUpperCase() + build.stage.slice(1).replace(/_/g, " ") };
}

export const useBuilds = (enabled: boolean) =>
  useQuery({
    queryKey: ["builds"],
    queryFn: () => request<BuildSummary[] | { builds: BuildSummary[] }>(BASE).then((b) => (Array.isArray(b) ? b : b.builds)),
    enabled,
    refetchInterval: (q) => (q.state.data?.some((b) => progressOf(b).is === "working") ? 4000 : false),
  });

export const useBuild = (id: string | null) =>
  useQuery({
    queryKey: ["build", id],
    queryFn: () => request<Build>(`${BASE}/${id}`),
    enabled: !!id,
    // The event stream brings news at once; this is for a stream that was cut.
    refetchInterval: (q) => (q.state.data && progressOf(q.state.data).is === "working" ? 4000 : false),
  });

export const useBuildDiff = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: ["build", id, "diff"],
    queryFn: async () => {
      const response = await fetch(`${BASE}/${id}/diff`);
      const text = await response.text();
      if (!response.ok) throw new Error("The changed lines could not be read.");
      try {
        const body = JSON.parse(text) as unknown;
        return typeof body === "string" ? body : ((body as { diff?: string }).diff ?? text);
      } catch {
        return text;
      }
    },
    enabled,
  });

export const startBuild = (brief: string) => request<{ build_id: string }>(BASE, { method: "POST", body: JSON.stringify({ brief }) });
export const act = (id: string, what: "enable" | "discard" | "revise", text?: string) => request<unknown>(`${BASE}/${id}/${what}`, { method: "POST", body: JSON.stringify(text ? { text } : {}) });
export const eventsOf = (id: string) => `${BASE}/${id}/events`;
