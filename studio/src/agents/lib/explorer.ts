import type { AnswerRecord, EngineRun, EvidenceItem, Fields, Run } from "@/agents/types";
import { formatValue } from "@/agents/lib/format";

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
