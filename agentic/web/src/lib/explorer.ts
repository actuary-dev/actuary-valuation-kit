import type { AnswerRecord, EngineRun, EvidenceItem, Fields, Run, ThreadEvent } from "@/api/types";
import { formatValue, titleCase } from "@/lib/format";

export function fields(value: unknown): Fields | undefined {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Fields : undefined;
}

export function formatShock(shock: number | null) {
  if (shock === null) return "Size unavailable";
  return `${shock > 0 ? "+" : ""}${formatValue({ value: shock, unit: "fraction" })}`;
}

export function matchesFigure(a: EvidenceItem, b: EvidenceItem) {
  return a.evidence_id === b.evidence_id ||
    a.provenance.parents?.includes(b.evidence_id) === true ||
    b.provenance.parents?.includes(a.evidence_id) === true;
}

// Matching cells from separate tool calls can have different evidence IDs. Link identical
// derivations by their inputs and function, without treating other figures in the same run as equal.
export function equivalentFigure(a: EvidenceItem, b: EvidenceItem) {
  if (matchesFigure(a, b)) return true;
  const left = a.provenance, right = b.provenance;
  return a.measure != null && a.measure === b.measure && a.unit === b.unit &&
    left.result_sha256 === right.result_sha256 && left.function === right.function &&
    left.query_sha256 === right.query_sha256 && a.step === b.step &&
    left.run_ids.join() === right.run_ids.join() && left.run_ids.length > 0 &&
    left.parents?.join() === right.parents?.join();
}

function bridgeKey(item: EvidenceItem) {
  const { function: fn, function_version, run_ids, parents, arguments: args } = item.provenance;
  if (item.shape !== "scalar" || !fn?.endsWith("crossbasis.bridge") || !parents?.length) return;
  return JSON.stringify([fn, function_version, run_ids, parents, args?.params]);
}

export function releasedBridge(record: AnswerRecord, evidence: EvidenceItem[]) {
  const released = new Set(record.evidence_ids);
  const anchor = evidence.find((item) => released.has(item.evidence_id) && bridgeKey(item));
  const key = anchor && bridgeKey(anchor);
  return key ? evidence.filter((item) => bridgeKey(item) === key) : [];
}

export const phaseNames = ["Intake", "Scope", "Plan", "Specialists", "Approval", "Jobs", "Synthesis", "Audit", "Release"] as const;
type Phase = typeof phaseNames[number];
type PhaseState = "waiting" | "running" | "done";

export const nodePhase: Record<string, Phase> = {
  intake: "Intake", clarify: "Scope", scope_resolver: "Scope", clarify_runs: "Scope", planner: "Plan", validate_plan: "Plan",
  dispatch: "Specialists", join: "Specialists", aoc: "Specialists", cross_basis: "Specialists",
  data_analyst: "Specialists", methodology: "Specialists", sensitivity: "Specialists",
  approval_gate: "Approval", await_approval: "Approval", job_waiter: "Jobs", job_notice: "Jobs", synthesiser: "Synthesis", critic: "Audit",
  audit_gate: "Audit", release: "Release", release_gate: "Release", renderer: "Release", finalise: "Release",
};

export function turnActivity(events: ThreadEvent[]) {
  const batches: ThreadEvent[][] = [];
  for (const event of events) {
    if (!batches.length || event.message === "Question received") batches.push([]);
    batches.at(-1)?.push(event);
  }
  return batches.map((turn) => {
    const phases = new Map<Phase, PhaseState>();
    const tasks = new Map<string, { agent: string; state: string }>();
    const jobs = new Map<string, Fields>();
    let calls = 0;
    let answerId: string | undefined;
    for (const event of turn) {
      const phase = nodePhase[event.node ?? ""];
      const { payload = {} } = event;
      if (phase) {
        if (event.kind === "node_started" || (event.kind === "tool_call" && !phases.has(phase))) phases.set(phase, "running");
        if (["scope", "plan", "draft", "audit", "answer", "node_finished"].includes(event.kind)) phases.set(phase, "done");
        if (event.kind === "interrupt") phases.set(phase, "waiting");
      }
      if (event.kind === "tool_call" && !["valuation-engine/wait_job", "valuation-engine/get_job"].includes(event.message)) calls++;
      const agent = typeof payload.agent === "string" ? payload.agent : event.node;
      if (agent && typeof payload.task_id === "string") {
        if (event.kind === "node_started" || event.kind === "node_finished") {
          tasks.set(payload.task_id, { agent,
            state: event.kind === "node_started" ? "running" : String(payload.status ?? "done") });
        }
      }
      if (event.kind === "job") {
        const key = typeof payload.request_id === "string" ? payload.request_id : String(payload.job_id ?? event.seq);
        jobs.set(key, { ...jobs.get(key), ...payload });
      }
      if (event.message === "Question received") phases.set("Intake", "running");
      if (event.message.startsWith("Decision received") || event.message.startsWith("Decision recorded")) {
        phases.set("Approval", "done");
      }
      if (event.kind === "answer" && typeof payload.answer_id === "string") answerId = payload.answer_id;
    }
    if (jobs.size) {
      const states = [...jobs.values()].map((job) => job.state ?? job.status);
      phases.set("Jobs", states.includes("pending_approval") ? "waiting" :
        states.every((status) => ["completed", "failed", "cancelled", "timed_out"].includes(String(status))) ?
          "done" : "running");
    }
    if (tasks.size && [...tasks.values()].some(({ state }) => state === "running")) phases.set("Specialists", "running");
    return { phases, tasks, jobs, calls, answerId, events: turn };
  });
}

export function conversation(thread: string | undefined, records: AnswerRecord[], current?: AnswerRecord | null) {
  const byId = new Map(records.filter((record) => record.thread_id === thread)
    .map((record) => [record.answer_id, record]));
  if (current) byId.set(current.answer_id, current);
  return [...byId.values()].sort((a, b) => a.created_at.localeCompare(b.created_at));
}

export function isValuation(run: Run): run is EngineRun {
  return "status" in run && run.status === "completed" && run.run_type === "Valuation" &&
    run.products.length === 1 && !run.parent_run_ids?.length && !/\[(?:aoc|shock_ladder) job_/.test(run.purpose);
}

export function scopedQuestion(product: string, measure: string, basis: string, runs: string[]) {
  return `Explain ${measure} for ${product} on the ${basis === "none" ? "reported" : titleCase(basis)} basis${runs.length ? `, using ${runs.join(" and ")}` : ""}.`;
}
