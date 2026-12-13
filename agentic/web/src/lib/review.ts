/** Reviewer workbench logic (WP14; plan §§8.5, 11 M1 and 14): rubric, shortcuts and history. */
import type {
  FailureCategory, Identity, QueueSection, ReviewFlag, ReviewQueue, ReviewQueueItem, ReviewRecord,
  ReviewRequest, ReviewVerdict, RubricScores,
} from "@/api/types";

export const criteria = [
  { key: "clarity", label: "Clarity", help: "The answer is easy to follow and answers the question asked." },
  { key: "caveats", label: "Caveats", help: "Limits, residuals and interpretations are stated where they matter." },
  { key: "no_over_claiming", label: "No over-claiming", help: "Causal and ranking claims stay within the evidence." },
  { key: "overall", label: "Overall", help: "Would you put your name to this answer?" },
] as const satisfies readonly { key: keyof RubricScores; label: string; help: string }[];
export type Criterion = typeof criteria[number]["key"];

export const verdicts: readonly { key: ReviewVerdict; label: string; shortcut: string }[] = [
  { key: "sign_off", label: "Sign off", shortcut: "S" },
  { key: "sign_off_with_comments", label: "Sign off with comments", shortcut: "C" },
  { key: "reject", label: "Reject", shortcut: "R" },
];
export const failures: readonly { key: FailureCategory; label: string }[] = [
  { key: "wrong_number", label: "Wrong number" },
  { key: "wrong_driver", label: "Wrong driver" },
  { key: "missing_caveat", label: "Missing caveat" },
  { key: "over_claim", label: "Over-claim" },
  { key: "misread_question", label: "Misread question" },
  { key: "other", label: "Other" },
];
export const flagLabels: Record<ReviewFlag, string> = {
  audit_qualified: "Audit qualified",
  critic_downgrade: "Critic downgrade",
  privacy_warning: "Privacy warning",
  citation_warning: "Citation warning",
};
export const sections: readonly { key: QueueSection; label: string; empty: string }[] = [
  { key: "review", label: "To review", empty: "Every released answer has a review." },
  { key: "annotation", label: "Annotation queue", empty: "No answer is flagged by the evaluators." },
  { key: "reviewed", label: "Reviewed", empty: "No review recorded yet." },
];

export interface ReviewDraft {
  scores: Partial<RubricScores>;
  verdict: ReviewVerdict | null;
  failure: FailureCategory | null;
  comment: string;
}
export const emptyDraft: ReviewDraft = { scores: {}, verdict: null, failure: null, comment: "" };

/** The criterion `step` places after `current`, kept within the rubric. */
export function moveCriterion(current: Criterion, step: number): Criterion {
  const index = criteria.findIndex((item) => item.key === current);
  return criteria[Math.min(criteria.length - 1, Math.max(0, index + step))].key;
}

export type ReviewAction =
  | { kind: "score"; criterion: Criterion; value: number; next: Criterion }
  | { kind: "move"; criterion: Criterion }
  | { kind: "verdict"; verdict: ReviewVerdict }
  | { kind: "submit" };

/** Keyboard shortcuts: 1–5 score the active criterion and move on, ↑/↓ (or K/J) change the
 * active criterion, S, C and R choose the verdict, Ctrl+Enter (⌘+Enter) submits. Keys typed in
 * a text field or a dialog never reach this function (see `fromEditable`). */
export function shortcut(
  event: { key: string; ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean; shiftKey?: boolean },
  active: Criterion,
): ReviewAction | null {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) return { kind: "submit" };
  if (event.ctrlKey || event.metaKey || event.altKey) return null;
  if (/^[1-5]$/.test(event.key)) {
    return { kind: "score", criterion: active, value: Number(event.key), next: moveCriterion(active, 1) };
  }
  const key = event.key.toLowerCase();
  if (event.key === "ArrowDown" || key === "j") return { kind: "move", criterion: moveCriterion(active, 1) };
  if (event.key === "ArrowUp" || key === "k") return { kind: "move", criterion: moveCriterion(active, -1) };
  const verdict = verdicts.find((item) => item.shortcut.toLowerCase() === key);
  return verdict && !event.shiftKey ? { kind: "verdict", verdict: verdict.key } : null;
}

/** Whether a key event comes from somewhere typing belongs: text fields, selects, dialogs. */
export function fromEditable(target: EventTarget | null) {
  if (!(target instanceof Element)) return false;
  return Boolean(target.closest("input, textarea, select, [contenteditable='true'], [role='dialog']"));
}

export function applyAction(draft: ReviewDraft, action: ReviewAction): ReviewDraft {
  if (action.kind === "score") return { ...draft, scores: { ...draft.scores, [action.criterion]: action.value } };
  if (action.kind === "verdict") {
    return { ...draft, verdict: action.verdict, failure: action.verdict === "reject" ? draft.failure : null };
  }
  return draft;
}

/** What still blocks submitting the draft, in the server's own terms (schemas/review.py). */
export function draftProblems(draft: ReviewDraft): string[] {
  const problems = criteria.filter(({ key }) => draft.scores[key] == null)
    .map(({ label }) => `Score ${label.toLowerCase()}.`);
  if (!draft.verdict) problems.push("Choose a verdict.");
  if (draft.verdict === "reject" && !draft.failure) problems.push("Name the failure category.");
  if (draft.verdict === "sign_off_with_comments" && !draft.comment.trim()) problems.push("Write the comments.");
  if (draft.comment.length > 4000) problems.push("Keep the comment within 4,000 characters.");
  return problems;
}

export function reviewRequest(item: ReviewQueueItem, draft: ReviewDraft): ReviewRequest {
  if (draftProblems(draft).length) throw new Error("The review is incomplete.");
  return {
    answer_id: item.answer_id, answer_sha256: item.answer_sha256, verdict: draft.verdict!,
    scores: draft.scores as RubricScores, comment: draft.comment.trim(),
    failure: draft.verdict === "reject" ? draft.failure : null,
  };
}

const person = (value: string) => value.trim().toLowerCase();

/** The server's four-eyes rule (governance/reviews.py), shown before a reviewer starts. */
export function reviewBlock(identity: Identity, item: ReviewQueueItem): string | null {
  if (identity.role !== "reviewer") return "Switch to the reviewer role to review answers.";
  if (person(identity.user) === person(item.requester_id)) {
    return "You asked this question. Another reviewer must review it (four-eyes rule).";
  }
  return null;
}

export type HistoryState = "current" | "superseded" | "stale";
/** Every review of the answer, newest first, with its state against the answer as it stands. */
export function historyRows(records: readonly ReviewRecord[], item: ReviewQueueItem) {
  return [...records].reverse().map((record) => ({
    record,
    state: (record.review_id === item.current?.review_id ? "current"
      : record.answer_sha256 !== item.answer_sha256 ? "stale" : "superseded") as HistoryState,
  }));
}

export function queueGroups(queue: ReviewQueue | undefined) {
  return sections.map((section) => ({
    ...section, items: queue?.items.filter((item) => item.section === section.key) ?? [],
  }));
}

/** The next answer to open after a review: the first one still waiting, else none. */
export function nextWaiting(queue: ReviewQueue | undefined, after: string) {
  return queue?.items.find((item) => item.section !== "reviewed" && item.answer_id !== after)?.answer_id;
}

export const verdictLabel = (verdict: ReviewVerdict) =>
  verdicts.find((item) => item.key === verdict)?.label ?? verdict;
export const failureLabel = (failure: FailureCategory | null) =>
  failures.find((item) => item.key === failure)?.label ?? "";
