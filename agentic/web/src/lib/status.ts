/** One vocabulary for every state the console shows: label, colour and icon. */
import {
  Archive, Ban, CircleAlert, CircleCheck, CircleDashed, CircleDot, CirclePause, CircleX, Clock3, History, LoaderCircle,
  PlugZap, Radio, RefreshCw, ShieldX, SearchX, type LucideIcon,
} from "lucide-react";
import type { JobView, ThreadSummary } from "@/api/types";
import { titleCase } from "./format";

export type Tone = "neutral" | "teal" | "positive" | "warning" | "negative";
export interface StatusMeta { label: string; tone: Tone; icon: LucideIcon; busy?: boolean }

const meta = (label: string, tone: Tone, icon: LucideIcon, busy = false): StatusMeta => ({ label, tone, icon, busy });
const completed = meta("Completed", "positive", CircleCheck);
const approval = meta("Awaiting approval", "warning", CirclePause);
const vocabulary: Record<string, StatusMeta> = {
  // Threads and answers
  running: meta("Running", "teal", LoaderCircle, true),
  awaiting_human: meta("Awaiting decision", "warning", CirclePause),
  answered: meta("Answered", "positive", CircleCheck),
  insufficient_evidence: meta("Insufficient evidence", "negative", SearchX),
  refused: meta("Refused", "negative", Ban),
  failed: meta("Failed", "negative", CircleX),
  // Audit verdicts
  pass: meta("Pass", "positive", CircleCheck),
  qualified: meta("Qualified", "warning", CircleAlert),
  fail: meta("Fail", "negative", CircleX),
  // Jobs and tasks
  requested: meta("Requested", "neutral", CircleDashed),
  queued: meta("Queued", "neutral", CircleDashed),
  awaiting_approval: approval,
  pending_approval: approval,
  awaiting_job: meta("Awaiting job", "warning", CirclePause),
  validating: meta("Validating", "teal", LoaderCircle, true),
  compiling: meta("Compiling", "teal", LoaderCircle, true),
  projecting: meta("Projecting", "teal", LoaderCircle, true),
  ingesting: meta("Ingesting", "teal", LoaderCircle, true),
  completed,
  done: completed,
  cancelled: meta("Cancelled", "neutral", Ban),
  timed_out: meta("Timed out", "negative", Clock3),
  skipped: meta("Skipped", "neutral", CircleDashed),
  // Reviews
  sign_off: meta("Signed off", "positive", CircleCheck),
  sign_off_with_comments: meta("Signed off with comments", "positive", CircleCheck),
  reject: meta("Rejected", "negative", CircleX),
  current: meta("Current", "teal", CircleDot),
  superseded: meta("Superseded", "neutral", History),
  stale: meta("Out of date", "warning", CircleAlert),
  // Comparisons
  identical: meta("Identical", "positive", CircleCheck),
  within_tolerance: meta("Within tolerance", "positive", CircleCheck),
  different: meta("Different", "warning", CircleAlert),
  // Whether a run stands as an official result
  official: meta("Official", "positive", CircleCheck),
  research: meta("Research only", "warning", CircleAlert),
  unrecorded: meta("Standing not recorded", "neutral", CircleDashed),
  // The service connection
  connecting: meta("Connecting", "neutral", LoaderCircle, true),
  connected: meta("Live service", "positive", PlugZap),
  reconnecting: meta("Reconnecting", "warning", RefreshCw, true),
  unreachable: meta("Not reachable", "negative", CircleX),
  access_refused: meta("Access refused", "negative", ShieldX),
  // The activity stream of one thread
  live: meta("Live", "teal", Radio),
  loading: meta("Loading", "neutral", LoaderCircle, true),
  paused: meta("Paused", "warning", CirclePause),
  recorded: meta("Recorded", "neutral", Archive),
  stopped: meta("Stopped", "negative", CircleX),
};

export function statusMeta(value: string): StatusMeta {
  return vocabulary[value] ?? { label: titleCase(value), tone: "neutral", icon: CircleDot };
}

/** A thread's state in one word: an answer the audit qualified is never shown as plainly answered. */
export function threadStatus({ status, verdict }: Pick<ThreadSummary, "status" | "verdict">) {
  return status === "answered" && verdict === "qualified" ? "qualified" : status;
}
/** Whether the current turn can still change by itself or through a decision. */
export function isActive(status?: ThreadSummary["status"]) {
  return status === "running" || status === "awaiting_human";
}

const ended = new Set(["completed", "failed", "cancelled", "timed_out"]);
export const jobEnded = (state: unknown) => ended.has(String(state));
/** The job's stage when it says more than its state. */
export function jobStage({ state, stage }: Pick<JobView, "state" | "stage">) {
  return stage && stage !== state && statusMeta(stage).label !== statusMeta(state).label ? stage : null;
}
