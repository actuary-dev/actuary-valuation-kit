/** The agent service, beside the studio at `/api/agents`. Its models: agentic/docs/interfaces.md. */
import { ApiError, request } from "@/api/client";
import { streamEvents, type StreamOptions } from "@/agents/events";
import type {
  AnswerRecord, AskRequest, BasesView, EvidenceDetail, ExperimentCatalog, ExperimentDetail, ExperimentRequest,
  ExperimentSummary, ExplorerPair, Identity, LaddersView, Measure, MovementView, OnlineQueue, OnlineScores, Passage,
  PendingInterrupt, ResumeRequest, ReviewQueue, ReviewRecord, ReviewRequest, Run, RunDescription, RunFilters, Scope,
  ServiceInfo, StudioRuns, ThreadEvent, ThreadSummary, ThreadView, TuningView, Waterfall,
} from "@/agents/types";

const BASE = "/api/agents";
const part = encodeURIComponent;

function address(path: string, params: object) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    for (const entry of Array.isArray(value) ? value : [value]) if (entry != null && entry !== "") query.append(key, String(entry));
  return BASE + path + (query.size ? `?${query}` : "");
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  const answer = await request<T & { error?: unknown; message?: string }>(path, { cache: "no-store", ...init });
  if (answer?.error === true) throw new ApiError(answer.message || "The agents could not do that. Try again.", 200);
  return answer;
}
const get = <T,>(path: string, params: object = {}) => send<T>(address(path, params));
const post = <T,>(path: string, body: object) => send<T>(BASE + path, { method: "POST", body: JSON.stringify(body) });

export const agents = {
  info: () => get<ServiceInfo>("/info"),
  /** Who this browser acts for. The server keeps it, so a page cannot claim to be another person. */
  identity: () => get<Identity>("/identity"),
  become: (person: Identity) => post<Identity>("/identity", person),
  tuning: () => get<TuningView>("/tuning"),
  experiments: () => get<ExperimentCatalog>("/experiments"),
  experiment: (id: string) => get<ExperimentDetail>(`/experiments/${part(id)}`),
  startExperiment: (body: ExperimentRequest) => post<ExperimentSummary>("/experiments", body),
  threads: () => get<ThreadSummary[]>("/threads"),
  ask: (body: AskRequest) => post<ThreadSummary>("/threads", body),
  thread: (id: string) => get<ThreadView>(`/threads/${part(id)}`),
  events: (id: string, after = 0) => get<ThreadEvent[]>(`/threads/${part(id)}/events`, { after }),
  stream: (id: string, options: StreamOptions) => streamEvents(fetch, `${BASE}/threads/${part(id)}/events`, options),
  resume: (id: string, body: ResumeRequest) => post<ThreadSummary>(`/threads/${part(id)}/resume`, body),
  interrupts: () => get<PendingInterrupt[]>("/interrupts"),
  answers: () => get<AnswerRecord[]>("/answers"),
  answer: (id: string) => get<AnswerRecord>(`/answers/${part(id)}`),
  evidence: (thread_id: string | undefined, id: string) => get<EvidenceDetail>(`/evidence/${part(id)}`, { thread_id }),
  runs: (filters: RunFilters = {}) => get<Run[]>("/runs", filters),
  studioRuns: () => get<StudioRuns>("/studio-runs"),
  run: (id: string) => get<RunDescription>(`/runs/${part(id)}`),
  rollforward: (id: string) => get<Waterfall>(`/runs/${part(id)}/rollforward`, { balance: "csm" }),
  measures: () => get<Measure[]>("/measures"),
  bases: (pair: ExplorerPair) => get<BasesView | null>("/views/bases", pair),
  ladders: (product: string) => get<LaddersView | null>("/views/ladders", { product }),
  movement: (pair: ExplorerPair) => get<MovementView | null>("/views/movement", pair),
  search: (q: string, scope: Scope[]) => get<Passage[]>("/docs/search", { q, scope }),
  reviewQueue: () => get<ReviewQueue>("/reviews/queue"),
  onlineScores: (window: number) => get<OnlineScores>("/online/scores", { window }),
  onlineQueue: () => get<OnlineQueue>("/online/queue"),
  reviews: (answer_id?: string) => get<ReviewRecord[]>("/reviews", { answer_id }),
  review: (body: ReviewRequest) => post<ReviewRecord>("/reviews", body),
};
export type Agents = typeof agents;
