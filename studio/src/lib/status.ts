import { AlertTriangle, Archive, Ban, Check, CheckCircle2, CircleDashed, CircleDot, CirclePause, CircleSlash, Clock, History, Loader2, Pencil, Radio, SearchX, ShieldCheck, XCircle, type LucideIcon } from "lucide-react";

// One word, one colour and one mark for every state, on every screen. The colour says what is
// asked of the person: nothing (neutral, ok), waiting (live), a decision (warn), a repair (bad).

export type Tone = "neutral" | "live" | "info" | "ok" | "warn" | "bad" | "edit";

export interface Status {
  label: string;
  tone: Tone;
  icon: LucideIcon;
}

const STATUSES = {
  // Runs, workbooks and governed jobs
  queued: { label: "Queued", tone: "neutral", icon: Clock },
  running: { label: "Running", tone: "live", icon: Loader2 },
  completed: { label: "Completed", tone: "ok", icon: CheckCircle2 },
  failed: { label: "Failed", tone: "bad", icon: XCircle },
  stopped: { label: "Stopped", tone: "neutral", icon: Ban },
  interrupted: { label: "Interrupted", tone: "warn", icon: AlertTriangle },
  // The run being set up
  unchecked: { label: "Not checked", tone: "neutral", icon: CircleDashed },
  checking: { label: "Checking", tone: "live", icon: Loader2 },
  uncheckable: { label: "Check failed", tone: "bad", icon: XCircle },
  halted: { label: "Check interrupted", tone: "warn", icon: AlertTriangle },
  changed: { label: "Changed since the check", tone: "warn", icon: AlertTriangle },
  saving: { label: "Saving changes", tone: "live", icon: Loader2 },
  unsaved: { label: "Changes not saved", tone: "warn", icon: AlertTriangle },
  checked: { label: "Checked", tone: "info", icon: Check },
  approved: { label: "Approved", tone: "ok", icon: ShieldCheck },
  edited: { label: "Edited", tone: "edit", icon: Pencil },
  // Checks and control totals
  passed: { label: "Passed", tone: "ok", icon: CheckCircle2 },
  unmatched: { label: "Does not pass", tone: "bad", icon: XCircle },
  ties: { label: "Ties", tone: "ok", icon: CheckCircle2 },
  "does not tie": { label: "Does not tie", tone: "bad", icon: XCircle },
  "not available": { label: "Not checked", tone: "neutral", icon: CircleSlash },
  unusable: { label: "Cannot be used", tone: "bad", icon: XCircle },
  // Questions to the agents, their answers and their jobs
  awaiting_human: { label: "Awaiting decision", tone: "warn", icon: CirclePause },
  answered: { label: "Answered", tone: "ok", icon: CheckCircle2 },
  insufficient_evidence: { label: "Not enough evidence", tone: "bad", icon: SearchX },
  refused: { label: "Refused", tone: "bad", icon: Ban },
  qualified: { label: "Qualified", tone: "warn", icon: AlertTriangle },
  requested: { label: "Requested", tone: "neutral", icon: CircleDashed },
  awaiting_approval: { label: "Awaiting approval", tone: "warn", icon: CirclePause },
  awaiting_job: { label: "Awaiting job", tone: "warn", icon: CirclePause },
  validating: { label: "Validating", tone: "live", icon: Loader2 },
  compiling: { label: "Compiling", tone: "live", icon: Loader2 },
  projecting: { label: "Projecting", tone: "live", icon: Loader2 },
  ingesting: { label: "Reading the results", tone: "live", icon: Loader2 },
  timed_out: { label: "Timed out", tone: "bad", icon: Clock },
  skipped: { label: "Skipped", tone: "neutral", icon: CircleDashed },
  // Reviews of an answer, and whether a run counts as an official result
  sign_off: { label: "Signed off", tone: "ok", icon: CheckCircle2 },
  sign_off_with_comments: { label: "Signed off with comments", tone: "ok", icon: CheckCircle2 },
  reject: { label: "Rejected", tone: "bad", icon: XCircle },
  current: { label: "Current", tone: "info", icon: CircleDot },
  superseded: { label: "Superseded", tone: "neutral", icon: History },
  stale: { label: "Out of date", tone: "warn", icon: AlertTriangle },
  official: { label: "Official", tone: "ok", icon: CheckCircle2 },
  research: { label: "Research only", tone: "warn", icon: AlertTriangle },
  unrecorded: { label: "Standing not recorded", tone: "neutral", icon: CircleDashed },
  // The activity of one question as it arrives
  connecting: { label: "Connecting", tone: "live", icon: Loader2 },
  reconnecting: { label: "Reconnecting", tone: "live", icon: Loader2 },
  loading: { label: "Loading", tone: "live", icon: Loader2 },
  live: { label: "Live", tone: "info", icon: Radio },
  paused: { label: "Paused", tone: "warn", icon: CirclePause },
  recorded: { label: "Recorded", tone: "neutral", icon: Archive },
} as const satisfies Record<string, Status>;

export type StatusKey = keyof typeof STATUSES;

// The job store and the workbook checks have their own words for the same states.
const SAME: Record<string, StatusKey> = { succeeded: "completed", cancelled: "stopped", PASS: "passed", FAIL: "unmatched", pass: "passed", fail: "unmatched", done: "completed", pending_approval: "awaiting_approval" };

/** The state of anything, by the name AVK stores for it. An unknown name is shown as it is. */
export function statusOf(name: string): Status {
  const key = SAME[name] ?? name;
  return (STATUSES as Record<string, Status>)[key] ?? { label: (name.charAt(0).toUpperCase() + name.slice(1)).replaceAll("_", " "), tone: "neutral", icon: CircleDashed };
}

/** Whether something is still under way, so that a screen keeps asking about it. */
export const active = (status: string | undefined) => status === "queued" || status === "running";

const STAGES: Record<string, string> = {
  queued: "Queued",
  starting: "Starting",
  validating: "Validating",
  projecting: "Projecting",
  writing: "Writing",
  verifying: "Verifying",
  completed: "Written",
};
export const stageLabel = (stage: string) => STAGES[stage] ?? stage.charAt(0).toUpperCase() + stage.slice(1).replace(/_/g, " ");

export const TONE_CLASS: Record<Tone, string> = {
  neutral: "bg-surface-2 text-text-2",
  live: "bg-signal-soft text-warn",
  info: "bg-accent-soft text-accent-text",
  ok: "bg-pos-soft text-pos",
  warn: "bg-warn-soft text-warn",
  bad: "bg-neg-soft text-neg",
  edit: "bg-edit text-warn",
};
