import type { JobView, ThreadSummary } from "@/agents/types";
import { statusOf } from "@/lib/status";

/** A thread's state in one word: an answer the audit qualified is never shown as plainly answered. */
export const threadStatus = ({ status, verdict }: Pick<ThreadSummary, "status" | "verdict">) => status === "answered" && verdict === "qualified" ? "qualified" : status;
/** Whether the current turn can still change by itself or through a decision. */
export const isActive = (status?: ThreadSummary["status"]) => status === "running" || status === "awaiting_human";

const ended = new Set(["completed", "failed", "cancelled", "timed_out"]);
export const jobEnded = (state: unknown) => ended.has(String(state));
/** The job's stage when it says more than its state. */
export const jobStage = ({ state, stage }: Pick<JobView, "state" | "stage">) => stage && stage !== state && statusOf(stage).label !== statusOf(state).label ? stage : null;
