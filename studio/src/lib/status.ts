import { AlertTriangle, Ban, Check, CheckCircle2, CircleDashed, CircleSlash, Clock, Loader2, Pencil, ShieldCheck, XCircle, type LucideIcon } from "lucide-react";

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
} as const satisfies Record<string, Status>;

export type StatusKey = keyof typeof STATUSES;

// The job store and the workbook checks have their own words for the same states.
const SAME: Record<string, StatusKey> = { succeeded: "completed", cancelled: "stopped", PASS: "passed", FAIL: "unmatched" };

/** The state of anything, by the name AVK stores for it. An unknown name is shown as it is. */
export function statusOf(name: string): Status {
  const key = SAME[name] ?? name;
  return (STATUSES as Record<string, Status>)[key] ?? { label: name.charAt(0).toUpperCase() + name.slice(1), tone: "neutral", icon: CircleDashed };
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
