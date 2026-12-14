/** Typed client for the HTTP endpoints in interfaces §7. */
import { streamEvents, type StreamOptions } from "./events";
import type {
  AnswerRecord, AskRequest, BasesView, CapabilityMatrix, ComparisonRequest, ComparisonResult, EvidenceDetail,
  EvidenceItem, ExperimentCatalog, ExperimentDetail, ExperimentRequest, ExperimentSummary,
  ExplorerPair, Identity, JobView, LaddersView, Measure, MovementView, Passage, PendingInterrupt, ResumeRequest, Run,
  RunDescription, RunFilters, Scope, ServiceInfo, ThreadEvent, ThreadSummary, ThreadView, TuningView, Waterfall,
  OnlineQueue, OnlineScores, ReviewQueue, ReviewRecord, ReviewRequest,
} from "./types";

export interface DocsSearch { q: string; scope?: Scope[]; product?: string }
export interface MeasureFilters { group_by?: string[]; case?: string }
export interface AgentApi {
  info(signal?: AbortSignal): Promise<ServiceInfo>;
  tuning(): Promise<TuningView>;
  experiments(): Promise<ExperimentCatalog>;
  experiment(id: string): Promise<ExperimentDetail>;
  startExperiment(body: ExperimentRequest): Promise<ExperimentSummary>;
  threads(): Promise<ThreadSummary[]>;
  ask(request: AskRequest): Promise<ThreadSummary>;
  thread(id: string): Promise<ThreadView>;
  events(id: string, after?: number): Promise<ThreadEvent[]>;
  stream(id: string, options: StreamOptions): Promise<void>;
  resume(id: string, request: ResumeRequest): Promise<ThreadSummary>;
  interrupts(): Promise<PendingInterrupt[]>;
  answers(): Promise<AnswerRecord[]>;
  answer(id: string): Promise<AnswerRecord>;
  evidence(thread: string | undefined, id: string): Promise<EvidenceDetail>;
  runs(filters?: RunFilters): Promise<Run[]>;
  run(id: string): Promise<RunDescription>;
  runMeasure(run: string, measure: string, filters?: MeasureFilters): Promise<EvidenceItem[]>;
  rollforward(run: string, balance?: string): Promise<Waterfall>;
  compare(request: ComparisonRequest): Promise<ComparisonResult>;
  measures(product?: string): Promise<Measure[]>;
  bases(pair: ExplorerPair): Promise<BasesView | null>;
  ladders(product: string): Promise<LaddersView | null>;
  movement(pair: ExplorerPair): Promise<MovementView | null>;
  capabilities(): Promise<CapabilityMatrix>;
  jobs(): Promise<JobView[]>;
  search(request: DocsSearch): Promise<Passage[]>;
  reviewQueue(): Promise<ReviewQueue>;
  onlineScores(window: number): Promise<OnlineScores>;
  onlineQueue(): Promise<OnlineQueue>;
  reviews(answerId?: string): Promise<ReviewRecord[]>;
  review(request: ReviewRequest): Promise<ReviewRecord>;
}

export class Unreachable extends Error {}
export class HttpError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

function withQuery(path: string, params: object) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    for (const entry of Array.isArray(value) ? value : [value]) {
      if (entry != null && entry !== "") query.append(key, String(entry));
    }
  }
  return query.size ? `${path}?${query}` : path;
}

export function createHttpClient(identity: Identity, fetcher: typeof fetch = fetch): AgentApi {
  const headers = { "X-AVK-User": identity.user, "X-AVK-Role": identity.role };
  async function request<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
    let response: Response;
    try {
      response = await fetcher(`/api${path}`, {
        method: body ? "POST" : "GET",
        headers: { ...headers, Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined, signal, cache: "no-store",
      });
    } catch (error) {
      if (signal?.aborted) throw error;
      throw new Unreachable("The AVK service could not be reached.");
    }

    const json = response.headers.get("content-type")?.includes("json");
    const missingInfo = path === "/info" && !json &&
      (response.ok || response.status === 404 || response.status >= 500);
    if ([502, 503, 504].includes(response.status) || missingInfo) {
      throw new Unreachable("The AVK service could not be reached.");
    }
    if (!response.ok) {
      const content = json ? await response.json().catch(() => null) : null;
      const detail = content?.message ?? content?.detail?.message ?? content?.detail;
      throw new HttpError(response.status, typeof detail === "string" ? detail : `Request failed (HTTP ${response.status}).`);
    }
    if (!json) throw new HttpError(response.status, "The AVK service returned an unexpected response.");
    const content = await response.json();
    if (content?.error === true) throw new HttpError(response.status, content.message || "The tool request failed.");
    return content as T;
  }

  const segment = encodeURIComponent;
  const threadPath = (id: string) => `/threads/${segment(id)}`;
  const runPath = (id: string) => `/runs/${segment(id)}`;

  return {
    info: (signal) => request("/info", undefined, signal),
    tuning: () => request("/tuning"),
    experiments: () => request("/experiments"),
    experiment: (id) => request(`/experiments/${segment(id)}`),
    startExperiment: (body) => request("/experiments", body),
    threads: () => request("/threads"),
    ask: (body) => request("/threads", body),
    thread: (id) => request(threadPath(id)),
    events: (id, after = 0) => request(withQuery(`${threadPath(id)}/events`, { after })),
    stream: (id, options) => streamEvents(fetcher, `/api${threadPath(id)}/events`,
      new Headers({ ...headers, Accept: "text/event-stream" }), options),
    resume: (id, body) => request(`${threadPath(id)}/resume`, body),
    interrupts: () => request("/interrupts"),
    answers: () => request("/answers"),
    answer: (id) => request(`/answers/${segment(id)}`),
    evidence: (thread_id, id) => request(withQuery(`/evidence/${segment(id)}`, { thread_id })),
    runs: (filters = {}) => request(withQuery("/runs", filters)),
    run: (id) => request(runPath(id)),
    runMeasure: (id, measure, filters = {}) => request(withQuery(`${runPath(id)}/measures/${segment(measure)}`, filters)),
    rollforward: (id, balance = "csm") => request(withQuery(`${runPath(id)}/rollforward`, { balance })),
    compare: (body) => request("/compare", body),
    measures: (product) => request(withQuery("/measures", { product })),
    bases: (params) => request(withQuery("/views/bases", params)),
    ladders: (product) => request(withQuery("/views/ladders", { product })),
    movement: (params) => request(withQuery("/views/movement", params)),
    capabilities: () => request("/capabilities"),
    jobs: () => request("/jobs"),
    search: (params) => request(withQuery("/docs/search", params)),
    reviewQueue: () => request("/reviews/queue"),
    onlineScores: (window) => request(withQuery("/online/scores", { window })),
    onlineQueue: () => request("/online/queue"),
    reviews: (answer_id) => request(withQuery("/reviews", { answer_id })),
    review: (body) => request("/reviews", body),
  };
}

/** The live service when it answers, else the demo transport, loaded only then (its recorded
 * fixtures are a separate chunk the live console never downloads). */
export async function selectBackend(live: AgentApi, demo: () => Promise<AgentApi>, forceDemo: boolean) {
  if (forceDemo) return { mode: "demo", api: await demo() } as const;
  const probe = new AbortController();
  const timeout = setTimeout(() => probe.abort(), 2500);
  try {
    await live.info(probe.signal);
    return { mode: "live", api: live } as const;
  } catch (error) {
    if (!(error instanceof Unreachable) && !probe.signal.aborted) throw error;
    return { mode: "demo", api: await demo() } as const;
  } finally {
    clearTimeout(timeout);
  }
}
