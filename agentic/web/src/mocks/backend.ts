/** Offline transport for the same HTTP contract (interfaces §8). */
import { HttpError, type AgentApi } from "@/api/client";
import { wait } from "@/api/events";
import { mayDecide } from "@/api/roles";
import type {
  AnswerRecord, Appendix, BasesView, ComparisonResult, EvidenceItem, ExplorerPair, Identity, JobView,
  LaddersView, Measure, MovementView, Passage, PendingInterrupt, Run, RunDescription, ServiceInfo,
  ThreadEvent, ThreadView, TuningView, Waterfall,
  ReviewFlag, ReviewQueueItem, ReviewRecord, BoundSelection, RunSelection,
} from "@/api/types";
import { isValuation } from "@/lib/explorer";
import catalogue from "./fixtures/catalogue.json";
import passages from "./fixtures/passages.json";
import recordings from "./fixtures/threads.json";
import tuning from "./fixtures/tuning.json";

interface Catalogue {
  info: ServiceInfo; runs: Run[]; descriptions: RunDescription[]; measures: Measure[];
  measure_values: EvidenceItem[]; waterfalls: Waterfall[]; comparisons: ComparisonResult[]; jobs: JobView[];
}
const catalog = catalogue as unknown as Catalogue;
const tuningView: TuningView = tuning;
const seeds = recordings as unknown as {
  threads: ThreadView[]; events: Record<string, ThreadEvent[]>;
};
interface ViewRecordings {
  bases: BasesView[]; ladders: LaddersView[]; movement: MovementView[];
}
const viewsFile = import.meta.glob<ViewRecordings>("./fixtures/views.json", { eager: true, import: "default" });
const explorer = viewsFile["./fixtures/views.json"];
const isPair = (left: ExplorerPair, right: ExplorerPair) =>
  left.product === right.product && left.run_a === right.run_a && left.run_b === right.run_b;

const viewEvidence = new Map<string, EvidenceItem>();
function indexEvidence(value: unknown) {
  if (!value || typeof value !== "object") return;
  if ("evidence_id" in value && typeof value.evidence_id === "string" && "provenance" in value) {
    viewEvidence.set(value.evidence_id, value as EvidenceItem);
    return;
  }
  Object.values(value).forEach(indexEvidence);
}
indexEvidence(explorer);
export const suggestions: readonly string[] = recordings.suggestions;


function uuid() {
  // randomUUID may be absent when the showcase is opened outside a secure context.
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (byte) =>
    byte.toString(16).padStart(2, "0")).join("");
}

/** A stand-in for the service's SHA-256 content digest (governance/reviews.py), 64 hex digits:
 * eight FNV-1a 32-bit hashes of the record's JSON with different seeds. */
function demoDigest(value: unknown) {
  const text = JSON.stringify(value);
  return Array.from({ length: 8 }, (_, seed) => {
    let hash = (0x811c9dc5 ^ (seed * 0x9e3779b1)) >>> 0;
    for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193) >>> 0;
    return hash.toString(16).padStart(8, "0");
  }).join("");
}

/** The deterministic evaluators' flags the demo can read from a record (service/reviews.py). */
function reviewFlags(answer: AnswerRecord): ReviewFlag[] {
  const flags: ReviewFlag[] = [];
  const a10 = answer.audit?.checks.find((check) => check.check === "A10");
  if (answer.verdict === "qualified") flags.push("audit_qualified");
  if (answer.audit?.checks.some((check) => check.check === "critic")) flags.push("critic_downgrade");
  if (!a10 || !a10.passed || a10.offending?.length) flags.push("citation_warning");
  return flags;
}

function notFound<T>(value: T | undefined | null, name: string): T {
  if (value == null) throw new HttpError(404, `${name} is unavailable in the demo.`);
  return value;
}

const workspace_id = "recorded-sample";
const valuations = catalog.runs.filter(isValuation);
function bind(selection: RunSelection, source: BoundSelection["source"]): BoundSelection {
  if (selection.workspace_id && selection.workspace_id !== workspace_id) {
    throw new HttpError(409, "Please select runs in the current workspace.");
  }
  function selected(id: string) {
    const run = notFound(valuations.find((run) => run.run_id === id), "Run");
    if (!run.products.includes(selection.product)) throw new HttpError(422, "Choose valuations for one product.");
    return { run_id: id, run_type: run.run_type, valuation_date: run.valuation_date,
      template_id: run.template_id, fingerprint: run.spec_sha256 };
  }
  const opening = selected(selection.opening_run_id);
  const closing = selected(selection.closing_run_id);
  if (opening.run_id === closing.run_id || opening.valuation_date > closing.valuation_date) {
    throw new HttpError(422, "Choose different opening and closing valuations in date order.");
  }
  const pair = { selection: { ...selection, workspace_id }, opening, closing };
  return { ...pair, source, digest: demoDigest(pair) };
}

function recordedSelection(view: ThreadView): BoundSelection | undefined {
  const roles = view.scope?.run_ids;
  if (!roles || typeof roles !== "object" || Array.isArray(roles)) return;
  const openings = Object.entries(roles).filter(([key]) => key.endsWith(":opening_valuation"));
  if (openings.length !== 1) return;
  const [role, opening_run_id] = openings[0];
  const product = role.split(":")[0];
  const closing_run_id = roles[`${product}:closing_valuation`];
  if (typeof opening_run_id !== "string" || typeof closing_run_id !== "string") return;
  // Some recordings predate valuation-pair binding.
  if (![opening_run_id, closing_run_id].every((id) => valuations.some((run) => run.run_id === id))) return;
  return bind({ kind: "run_pair", product, opening_run_id, closing_run_id }, "question");
}

let sample: ReturnType<typeof createDemoStore> | undefined;
let sampleSession = 0;
export function sampleClient(identity: Identity, session: number) {
  if (!sample || session !== sampleSession) sample = createDemoStore();
  sampleSession = session;
  return sample.client(identity);
}

export function createDemoStore() {
  const views = new Map<string, ThreadView>();
  const records = new Map<string, AnswerRecord>();
  const ledger = new Map<string, Map<string, EvidenceItem>>();
  const timelines = new Map(Object.entries(seeds.events).map(([id, events]) => [id, structuredClone(events)]));
  const releaseQueue = new Map<string, ThreadView>();
  const reviewLog: ReviewRecord[] = [];
  const current = (id: string) => notFound(views.get(id), "Thread");
  const answers = () => [...records.values()];
  function remember(view: ThreadView) {
    const { thread_id: id } = view.summary;
    views.set(id, view);
    if (view.answer) records.set(view.answer.answer_id, view.answer);
    const items = ledger.get(id) ?? new Map<string, EvidenceItem>();
    for (const item of view.evidence ?? []) items.set(item.evidence_id, item);
    ledger.set(id, items);
  }
  for (const view of seeds.threads) remember({ ...structuredClone(view), selection: recordedSelection(view) });

  function addEvent(id: string, kind: ThreadEvent["kind"], message: string,
    detail: Pick<ThreadEvent, "node" | "payload"> = {}) {
    const events = timelines.get(id) ?? [];
    events.push({ ...detail, seq: (events.at(-1)?.seq ?? 0) + 1, thread_id: id, at: new Date().toISOString(), kind, message });
    timelines.set(id, events);
  }

  function conclusion(view: ThreadView, status: ThreadView["summary"]["status"], markdown: string): AnswerRecord {
    return {
      answer_id: `demo-${uuid()}`, thread_id: view.summary.thread_id, question: view.summary.question,
      user_id: view.summary.user_id, status, verdict: status === "answered" ? "qualified" : "fail",
      markdown, draft_sha256: "74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b",
      evidence_ids: [], appendix: [], citations: [], approvals: view.approvals ?? [],
      audit: null, created_at: new Date().toISOString(),
    };
  }

  function reviewQueue() {
    const released = answers().filter((answer) => answer.status === "answered");
    const digests = new Map(released.map((answer) => [answer.answer_id, demoDigest(answer)]));
    const current = new Map<string, ReviewRecord>();
    for (const record of reviewLog) {
      if (digests.get(record.answer_id) === record.answer_sha256) current.set(record.answer_id, record);
    }
    const order = { review: 0, annotation: 1, reviewed: 2 } as const;
    const items: ReviewQueueItem[] = released.map((answer) => {
      const flags = reviewFlags(answer);
      const review = current.get(answer.answer_id) ?? null;
      return {
        answer_id: answer.answer_id, answer_sha256: digests.get(answer.answer_id)!, thread_id: answer.thread_id,
        question: answer.question, requester_id: answer.user_id, status: answer.status, verdict: answer.verdict,
        created_at: answer.created_at, section: review ? "reviewed" : flags.length ? "annotation" : "review",
        flags, current: review, reviews: reviewLog.filter((record) => record.answer_id === answer.answer_id).length,
      };
    });
    const waiting = items.filter((item) => !item.current)
      .sort((a, b) => order[a.section] - order[b.section] || a.created_at.localeCompare(b.created_at));
    const reviewed = items.filter((item) => item.current)
      .sort((a, b) => b.current!.created_at.localeCompare(a.current!.created_at));
    return {
      items: [...waiting, ...reviewed], released: released.length, reviewed: current.size,
      signed_off: [...current.values()].filter((record) => record.verdict !== "reject").length,
    };
  }

  function client(identity: Identity): AgentApi {
    // As the service does: only a reviewer sees an answer that still waits for its release.
    const held = (view: ThreadView) => !["reviewer", "admin"].includes(identity.role) &&
      !!view.pending?.some((item) => item.kind === "release_answer");
    const shown = (view: ThreadView): ThreadView => held(view) ? {
      summary: view.summary, selection: view.selection, scope: view.scope, plan: view.plan, jobs: view.jobs,
      pending: view.pending?.map((item) => item.kind === "release_answer" ? { ...item, payload: {
        reason: "A reviewer sees the draft here while its runs can be verified." } } : item),
    } : view;
    return {
      info: async () => ({ ...catalog.info, workspace_id, user: { user_id: identity.user, role: identity.role } }),
      tuning: async () => structuredClone(tuningView),
      experiments: async () => ({ experiments: [], settings: [], targets: [] }),
      experiment: async () => { throw new Error("Experiment unavailable in demo mode."); },
      startExperiment: async () => { throw new Error("Experiments require the live service."); },
      threads: async () => [...views.values()].map((view) => view.summary),
      thread: async (id) => shown(current(id)),
      ask: async (request) => {
        if (identity.role === "viewer") throw new HttpError(403, "A requester or reviewer can submit a question.");
        if (request.question.trim().length < 3 || request.question.length > 2000) {
          throw new HttpError(422, "Enter a question between 3 and 2,000 characters.");
        }
        const id = request.thread_id ?? uuid();
        const before = request.thread_id ? current(id) : undefined;
        if (before?.pending?.length) throw new HttpError(409, "Resolve the pending decision before continuing.");
        if (before?.summary.status === "running") throw new HttpError(409, "The thread is already running.");
        const selection = request.selection ? bind(request.selection, "request") :
          before?.selection ? bind(before.selection.selection, "thread") : undefined;
        const source = seeds.threads.find((view) => {
          if (view.summary.question.toLowerCase() !== request.question.trim().toLowerCase()) return false;
          if (!selection) return true;
          const recorded = recordedSelection(view);
          return recorded?.selection.product === selection.selection.product &&
            recorded.opening.run_id === selection.opening.run_id && recorded.closing.run_id === selection.closing.run_id;
        });
        const now = new Date().toISOString();
        const summary = {
          thread_id: id, question: request.question, status: "running" as const, verdict: null,
          created_at: before?.summary.created_at ?? now, updated_at: now, user_id: identity.user,
        };
        const view = { summary, selection };
        views.set(id, view);
        addEvent(id, "status", "Question received");
        const review = request.tags?.includes("external") && source?.summary.status === "answered";
        const replay = source ? seeds.events[source.summary.thread_id].filter((event) =>
          event.message !== "Question received" && event.kind !== "answer") : [];
        let offset = 0;
        function advance() {
          const next = replay[offset++];
          if (next) {
            if (next.kind === "plan" && source?.plan) views.set(id, { ...view, plan: source.plan });
            const payload = review && ["finding", "draft", "interrupt"].includes(next.kind)
              ? { kind: next.payload?.kind ?? null } : next.payload;
            addEvent(id, next.kind, next.message, { node: next.node, payload });
            // Recorded runs log dozens of events: replay them within about two seconds.
            setTimeout(advance, Math.min(180, 2000 / replay.length));
            return;
          }
          const finished = source ? structuredClone(source) : {
            ...view,
            answer: conclusion(view, "insufficient_evidence",
              "The demo has no evidence for this question. Choose a suggested walkthrough to replay its recorded evidence."),
          };
          const verdict = source?.summary.verdict ?? finished.answer?.verdict ?? null;
          const bound = selection ?? (source ? recordedSelection(source) : undefined);
          const metadata = bound && {
            product: bound.selection.product, source: selection?.source ?? "latest" as const,
            digest: bound.digest,
            run_ids: { [`${bound.selection.product}:opening_valuation`]: bound.opening.run_id,
              [`${bound.selection.product}:closing_valuation`]: bound.closing.run_id },
            dates: { [`${bound.selection.product}:opening_valuation`]: bound.opening.valuation_date,
              [`${bound.selection.product}:closing_valuation`]: bound.closing.valuation_date },
          };
          const updated: ThreadView = {
            ...finished, selection: bound, summary: { ...summary, status: source?.summary.status ?? "insufficient_evidence",
              verdict, updated_at: new Date().toISOString() },
            answer: finished.answer ? { ...finished.answer, answer_id: `demo-${uuid()}`,
              user_id: identity.user, thread_id: id, question: request.question, created_at: new Date().toISOString(),
              extra: { ...finished.answer.extra, selection: metadata ?? null } } : null,
            pending: source?.pending?.map((item) => ({ ...item, interrupt_id: uuid(), thread_id: id })),
          };
          if (review && updated.answer) {
            releaseQueue.set(id, updated);
            const item: PendingInterrupt = {
              interrupt_id: uuid(), thread_id: id, kind: "release_answer", title: "Review external release",
              required_role: "reviewer", allowed_decisions: ["release", "return_for_rework"], created_at: now,
              payload: { answer: updated.answer.markdown, audit: JSON.parse(JSON.stringify(updated.answer.audit)),
                run_standing: Object.fromEntries(updated.answer.appendix.flatMap((item) => item.run_ids).map((run) => [run, "unrecorded"])) },
            };
            remember({ ...updated, answer: null, pending: [item],
              summary: { ...updated.summary, status: "awaiting_human" } });
            addEvent(id, "interrupt", item.title, { node: "release_gate", payload: { kind: item.kind } });
          } else {
            remember(updated);
            if (updated.answer) addEvent(id, "answer", "Answer record available", {
              node: "renderer", payload: { answer_id: updated.answer.answer_id, status: updated.answer.status },
            });
            addEvent(id, "status", "Thread updated", { payload: { status: updated.summary.status } });
          }
        }
        setTimeout(advance, 180);
        return summary;
      },
      events: async (id, after = 0) => (timelines.get(id) ?? []).filter((event) => event.seq > after),
      stream: async (id, { after, signal, onEvent, onState }) => {
        current(id);
        let cursor = after;
        onState?.("connected");
        while (!signal.aborted) {
          for (const event of timelines.get(id) ?? []) {
            if (signal.aborted) return;
            if (event.seq <= cursor) continue;
            cursor = event.seq;
            onEvent(event);
          }
          await wait(250, signal);
        }
      },
      interrupts: async () => [...views.values()].flatMap((view) => shown(view).pending ?? []),
      resume: async (id, request) => {
        const view = current(id);
        const item = notFound(view.pending?.find((entry) => entry.interrupt_id === request.interrupt_id), "Decision");
        if (!mayDecide(identity, item, view.summary.user_id)) throw new HttpError(403, "This role cannot make the decision.");
        if (!item.allowed_decisions.includes(request.decision)) throw new HttpError(422, "That decision is unavailable.");
        if (request.decision === "choice" && typeof request.value?.choice !== "string") {
          throw new HttpError(422, "Select or enter a scope.");
        }
        if (request.decision === "edit" && !request.value?.spec) throw new HttpError(422, "Provide an edited spec.");
        const released = request.decision === "release" ? releaseQueue.get(id) ??
          seeds.threads.find(({ summary }) => summary.thread_id === "capital-bases") : undefined;
        releaseQueue.delete(id);
        const now = new Date().toISOString();
        const status = released ? "answered" : request.decision === "reject" ? "refused" : "insufficient_evidence";
        const summary = { ...view.summary, status, verdict: released?.answer?.verdict ?? "fail", updated_at: now } as const;
        const approvals = [...(view.approvals ?? []), {
          interrupt: item.kind, decision: request.decision, decided_by: identity.user, role: identity.role,
          decided_at: now, note: request.note,
        }];
        const decisionView = { ...view, summary, pending: [], approvals };
        const answer = released?.answer ? {
          ...released.answer, answer_id: `demo-${uuid()}`, thread_id: id,
          user_id: view.summary.user_id, question: view.summary.question, approvals, created_at: now,
        } : conclusion(decisionView, status,
          request.decision === "reject" ? "The request was rejected."
            : "The demo saved your decision. A live service is needed to continue this workflow.");
        remember({ ...decisionView, answer, audit: answer.audit, evidence: released?.evidence ?? [] });
        addEvent(id, "status", `Decision recorded · ${request.decision.replaceAll("_", " ")}`);
        addEvent(id, "answer", "Answer record available", {
          node: "renderer", payload: { answer_id: answer.answer_id, status },
        });
        return summary;
      },
      answers: async () => answers(),
      answer: async (id) => notFound(answers().find((answer) => answer.answer_id === id), "Answer"),
      evidence: async (thread, id) => {
        if (thread && held(current(thread))) throw new HttpError(404, "Evidence is unavailable until the answer is released.");
        const item = notFound(thread ? ledger.get(thread)?.get(id) : viewEvidence.get(id), "Evidence");
        const appendix: Appendix = answers().filter((answer) => answer.thread_id === thread)
          .flatMap((answer) => answer.appendix).find((entry) => entry.evidence_id === id) ?? {
          evidence_id: id, label: item.label, formatted: "", run_ids: item.provenance.run_ids,
          query_or_function: item.provenance.query_sql ?? item.provenance.function ?? item.provenance.tool,
          source_digests: item.provenance.source_files.flatMap((file) => file.sha256 ? [file.sha256] : []),
        };
        return { item, appendix };
      },
      runs: async (filters = {}) => catalog.runs.filter((run) => {
        if (filters.product && !run.products.includes(filters.product)) return false;
        if (filters.run_type && run.run_type !== filters.run_type) return false;
        if (filters.kind && filters.kind !== ("kind" in run ? run.kind : "engine_run")) return false;
        const date = "valuation_date" in run ? run.valuation_date : "";
        if (filters.valuation_date_from && (!date || date < filters.valuation_date_from)) return false;
        if (filters.valuation_date_to && (!date || date > filters.valuation_date_to)) return false;
        const settings = catalog.descriptions.find((item) => item.run_id === run.run_id)?.settings;
        return !filters.template_id || settings?.template_id === filters.template_id;
      }).slice(0, filters.limit ?? 50),
      run: async (id) => notFound(catalog.descriptions.find((run) => run.run_id === id), "Run"),
      runMeasure: async (run, measure, filter = {}) => {
        if (filter.group_by?.length || (filter.case && filter.case !== "Base")) {
          throw new HttpError(404, "Only the recorded aggregate Base case is available in demo data.");
        }
        return catalog.measure_values.filter((item) => item.measure === measure && item.provenance.run_ids[0] === run);
      },
      rollforward: async (id, balance = "csm") => notFound(catalog.waterfalls.find((item) =>
        item.run_id === id && item.balance === balance), "Waterfall"),
      compare: async ({ run_a, run_b, measures, group_by }) => {
        if (group_by.length) throw new HttpError(404, "Grouped comparisons are unavailable in the demo.");
        const comparison = notFound(catalog.comparisons.find((item) =>
          item.run_a === run_a && item.run_b === run_b), "Comparison");
        const rows = comparison.rows.filter((row) => measures.includes(row.measure));
        if (new Set(rows.map((row) => row.measure)).size !== new Set(measures).size) {
          throw new HttpError(404, "The demo comparison covers the statutory total reserve.");
        }
        return { ...comparison, rows };
      },
      measures: async (product) => catalog.measures.filter((measure) => !product ||
        measure.product === product || measure.products === "any" || measure.products?.includes(product)),
      bases: async (pair) => explorer?.bases.find((view) => isPair(view, pair)) ?? null,
      ladders: async (product) => explorer?.ladders.find((view) => view.product === product) ?? null,
      movement: async (pair) => explorer?.movement.find((view) => isPair(view, pair)) ?? null,
      capabilities: async () => catalog.info.capabilities!,
      jobs: async () => catalog.jobs,
      search: async ({ q, scope, product }) => (passages as Passage[]).filter((passage) => {
        if (scope?.length && !scope.includes(passage.doc_type)) return false;
        if (product && product !== passage.product) return false;
        const text = [passage.passage_id, passage.path, passage.anchor, passage.heading, passage.text].join(" ").toLowerCase();
        return q.toLowerCase().split(/\s+/).some((word) => word && text.includes(word));
      }),
      reviewQueue: async () => structuredClone(reviewQueue()),
      onlineScores: async (window) => ({
        window, scored: 0, not_scored: 0,
        // The demo transport scores no answers: every metric is unobserved.
        metrics: {
          numeric_fidelity: { passed: 0, total: 0, rate: null, threshold: 1, within_budget: null },
          traceability: { passed: 0, total: 0, rate: null, threshold: 1, within_budget: null },
          privacy: { passed: 0, total: 0, rate: null, threshold: 1, within_budget: null },
          citation_validity: { passed: 0, total: 0, rate: null, threshold: 1, within_budget: null },
          latency: { passed: 0, total: 0, rate: null, threshold: null, within_budget: null },
          model_tokens: { passed: 0, total: 0, rate: null, threshold: null, within_budget: null },
        },
      }),
      onlineQueue: async () => ({ waiting: 0, items: [] }),
      reviews: async (answerId) => reviewLog.filter((record) => !answerId || record.answer_id === answerId),
      review: async (request) => {
        if (identity.role !== "reviewer") throw new HttpError(403, "Only a reviewer can review an answer.");
        const answer = notFound(answers().find((entry) => entry.answer_id === request.answer_id), "Answer");
        if (answer.user_id.trim().toLowerCase() === identity.user.trim().toLowerCase()) {
          throw new HttpError(403, "The requester of an answer cannot review it (four-eyes rule).");
        }
        if (answer.status !== "answered") throw new HttpError(422, "Only released answers are reviewed.");
        if (demoDigest(answer) !== request.answer_sha256) {
          throw new HttpError(409, "The answer changed since it was opened. Reload it before reviewing.");
        }
        const comment = request.comment?.trim() ?? "";
        const failure = request.failure ?? null;
        if ((request.verdict === "reject") !== (failure !== null) ||
          (request.verdict === "sign_off_with_comments" && !comment)) {
          throw new HttpError(422, "The request does not fit the contract.");
        }
        const supersedes = reviewQueue().items.find((item) => item.answer_id === answer.answer_id)?.current;
        const record: ReviewRecord = {
          ...request, comment, failure, review_id: `rev_${uuid()}`, thread_id: answer.thread_id,
          requester_id: answer.user_id, reviewer_id: identity.user, role: identity.role,
          created_at: new Date().toISOString(), supersedes: supersedes?.review_id ?? null,
        };
        reviewLog.push(record);
        return record;
      },
    };
  }
  return { client };
}
