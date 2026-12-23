/** Readable names for identifiers. The identifier itself shows on hover only. */
import type { EvidenceItem, ThreadEvent } from "@/api/types";
import { formatValue, productName, titleCase } from "./format";
import { statusMeta } from "./status";

/** Result columns have the engine's plain names, by the rules Studio uses. */
export { columnLabel, readable, variableHint } from "../../../../studio/src/lib/columns";

const tools: Record<string, string> = {
  "actuarial-data": "Actuarial data", "valuation-engine": "Valuation engine", "methodology-docs": "Methodology library",
  attribute_movement: "Split a movement by dimension", check_identity: "Check an accounting identity",
  compare_runs: "Compare two runs", describe_run: "Describe a run", diff_assumptions: "Compare assumption sets",
  get_assumption_table: "Read an assumption table", get_evidence: "Read an evidence record",
  get_measure: "Read a measure", get_rollforward: "Read a roll-forward", list_assumption_sets: "List assumption sets",
  list_measures: "List measures", list_runs: "List valuation runs", query_sql: "Query run results",
  run_analytic: "Calculate from run results",
  cancel_job: "Cancel a job", describe_capabilities: "Read product capabilities", estimate_cost: "Estimate the compute cost",
  get_aoc_result: "Read the analysis of change", get_cashflow_vectors: "Read cash flows", get_job: "Check a job",
  get_ladder_result: "Read the shock ladder", get_run: "Read a run", issue_approval: "Record the approval",
  list_jobs: "List jobs", list_templates: "List run templates", run_sandboxed_script: "Run a sandboxed script",
  submit_aoc: "Start an analysis of change", submit_cohort_rerun: "Start a cohort rerun", submit_run: "Start a run",
  submit_shock_ladder: "Start a shock ladder", validate_run_spec: "Check a run specification", wait_job: "Wait for the job",
  explain_formula: "Explain a formula", get_governance_record: "Read a governance record",
  get_output_column: "Read an output column", get_passage: "Read a passage",
  get_regulatory_reference: "Read a regulatory reference", get_run_settings_explained: "Explain the run settings",
  get_section: "Read a section", search_methodology: "Search the methodology",
};
export function toolName(id: string) {
  const name = id.split("/").at(-1) ?? id;
  return tools[name] ?? titleCase(name.replaceAll("-", " "));
}

const steps: Record<string, string> = {
  aoc: "Analysis of change", cross_basis: "Cross-basis comparison", data_analyst: "Data analysis",
  methodology: "Methodology", sensitivity: "Sensitivity analysis",
  service: "Service", intake: "Intake", scope_resolver: "Scope", planner: "Planning", validate_plan: "Plan check",
  dispatch: "Task dispatch", approval_gate: "Approval", job_waiter: "Job monitor", synthesiser: "Drafting",
  critic: "Reasoning review", audit_gate: "Audit", release_gate: "Release", renderer: "Answer rendering", finalise: "Completion",
};
/** A specialist or a graph step. */
export const stepName = (id: string) => steps[id] ?? titleCase(id);

const runTypes: Record<string, string> = {
  StressCapital: "Stress capital", IFRS17: "IFRS 17", TechnicalProvisions: "Technical provisions",
};
export const runTypeName = (id: string) => runTypes[id] ?? id;
const bases: Record<string, string> = {
  reserving: "Reserving", be: "Best estimate", mc: "Market-consistent", ifrs_current: "IFRS 17, current rates",
  ifrs_locked: "IFRS 17, locked-in rates", none: "Not basis-specific",
};
export const basisName = (id: string) => bases[id] ?? titleCase(id);
/** Decision titles arrive with a bare task number. */
export const decisionTitle = (title: string) => title.replace(/\bfor (t\d+)$/, "for task $1");
/** A run's purpose in words: product codes named, and the engine's "[shock_ladder job_1: Base]" tag cut to its case. */
export const purposeName = (purpose: string) => purpose.replace(/\b[A-Z]+(?:_[A-Z]+)+\b/g, productName)
  .replace(/\s*\[\w+ job_\w+: ([^\]]+)\]$/, (_tag, part: string) => ` · ${part.replace(/^./, (letter) => letter.toUpperCase())}`);
const acronyms = /\b(csm|ri|ifrs|bel|mcev|pv)\b/gi;
/** A measure's sign convention in words. */
export const signName = (sign: string) => titleCase(sign).replace(acronyms, (word) => word.toUpperCase());
const figures: Record<string, string> = {
  "attribution.delta": "Change in", "attribution.pct_change": "Percentage change in", "ratios.book_ratio": "Ratio of",
  "crossbasis.bridge": "Bridge between bases,", "sensitivity.asymmetry_ratio": "Asymmetry ratio of",
  "sensitivity.convexity": "Convexity of", "sensitivity.effective_duration": "Effective duration of",
};
/** An evidence label in words. The engine labels some figures with the function that computed them. */
export function figureName(label: string) {
  const [, id, subject] = /^([a-z_]+\.[a-z_.]+)(?: \((.*)\))?$/.exec(label) ?? [];
  if (!id) return label;
  if (figures[id] && subject) return `${figures[id]} ${subject}`;
  return titleCase(id.split(".").slice(1).join(" ").replace(/^(sequential|rank_drivers|check_sum|bite|kink_locator) /, "")) + (subject ? `: ${subject}` : "");
}
/** The short form of a run ID. */
export const shortRun = (id: string) => id.replace(/^run_/, "").slice(-8);

const messages: Record<string, string> = {
  interpretation: "Question interpreted", "runs resolved": "Valuation runs chosen", "draft written": "Draft written",
  "plan validated": "Plan checked", "no plan": "No plan was needed",
};
const decisions: Record<string, string> = {
  approve: "approved", edit: "edited specification approved", reject: "rejected", release: "answer released",
  return_for_rework: "returned for rework", choice: "scope confirmed",
};

export interface ActivityRow {
  key: number; at: string; kind: ThreadEvent["kind"]; title: string; note?: string; id?: string;
  /** A tool call with no result yet, or a step that has started. */
  open?: boolean; events: ThreadEvent[];
}

function describe(event: ThreadEvent): Pick<ActivityRow, "title" | "note" | "id"> {
  const { message, node, payload = {} } = event;
  const step = node ? stepName(node) : undefined;
  const note = typeof payload.detail === "string" ? payload.detail : step;
  if (event.kind === "tool_call" || event.kind === "tool_result") return { title: toolName(message), id: message, note };
  if (event.kind === "finding") return { title: "Finding recorded", id: message, note };
  const task = /^(\w+) (t\d+): (.+)$/.exec(message);
  if (task && (event.kind === "node_started" || event.kind === "node_finished")) {
    const outcome = event.kind === "node_started" ? "started" : statusMeta(task[3]).label.toLowerCase();
    return { title: `${stepName(task[1])} ${outcome}`, id: `task ${task[2]}`,
      note: event.kind === "node_started" ? (typeof payload.detail === "string" ? payload.detail : task[3]) : undefined };
  }
  const job = /^compute requested by (t\d+): (\w+)$/.exec(message);
  if (job) return { title: `Compute requested: ${toolName(job[2]).toLowerCase()}`, id: `task ${job[1]}`, note };
  const submitted = /^submitted (\w+) for (t\d+)$/.exec(message);
  if (submitted) return { title: `Job submitted: ${toolName(submitted[1]).toLowerCase()}`, id: `task ${submitted[2]}`, note };
  const finished = /^(job_\w+): (\w+)$/.exec(message);
  if (finished) return { title: `Job ${statusMeta(finished[2]).label.toLowerCase()}`, id: finished[1], note };
  const tail = (pattern: RegExp) => pattern.exec(message)?.[1];
  const verdict = tail(/^audit verdict: (\w+)$/);
  if (verdict) return { title: `Audit verdict: ${statusMeta(verdict).label.toLowerCase()}`, note };
  const answered = tail(/^answer (\w+)$/) ?? tail(/^Thread ([a-z ]+)$/)?.replaceAll(" ", "_");
  if (answered) return { title: event.kind === "answer" ? `Answer recorded: ${statusMeta(answered).label.toLowerCase()}` :
    `Thread is now ${statusMeta(answered).label.toLowerCase()}`, note };
  const decision = tail(/^Decision received: (\w+)$/);
  if (decision) return { title: `Decision received: ${decisions[decision] ?? decision}`, note };
  const plan = tail(/^plan for attempt (\d+)$/);
  if (plan) return { title: plan === "1" ? "Task plan written" : `Task plan written, attempt ${plan}`, note };
  const dispatched = tail(/^dispatching (.+)$/);
  if (dispatched) return { title: "Tasks started", id: dispatched, note };
  if (event.kind === "interrupt") return { title: decisionTitle(message), note };
  return { title: messages[message] ?? message.replace(/^./, (letter) => letter.toUpperCase()), note };
}

/** One row per event, with each tool result folded into the call it answers. */
export function activityRows(events: readonly ThreadEvent[]): ActivityRow[] {
  const rows: ActivityRow[] = [];
  for (const event of events) {
    if (event.kind === "tool_result") {
      const call = rows.find((row) => row.open && row.id === event.message && row.events[0].node === event.node);
      if (call) {
        call.open = false;
        call.events.push(event);
        continue;
      }
    }
    rows.push({ key: event.seq, at: event.at, kind: event.kind, open: event.kind === "tool_call", ...describe(event),
      events: [event] });
  }
  return rows;
}

/** A figure in a table, with zero as a dash. Labels and answers keep the exact value. */
export const tableValue = (item: Pick<EvidenceItem, "unit" | "value">) =>
  item.value === 0 ? "–" : item.value == null ? "n/a" : formatValue(item);
