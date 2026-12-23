/** Readable names for identifiers. The identifier itself shows on hover only. */
import type { EvidenceItem, ThreadEvent } from "@/api/types";
import { columnLabel, inside, readable } from "../../../../studio/src/lib/columns";
import { formatValue, productName, titleCase } from "./format";
import { statusMeta } from "./status";

/** Result columns have the engine's plain names, by the rules Studio uses. */
export { columnLabel, inside, readable, variableHint } from "../../../../studio/src/lib/columns";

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
  service: "Service", intake: "Intake", clarify: "Question to you", scope_resolver: "Scope", clarify_runs: "Choice of runs", planner: "Planning", validate_plan: "Plan check",
  dispatch: "Task dispatch", join: "Findings collected", approval_gate: "Approval", await_approval: "Approval",
  job_waiter: "Job monitor", job_notice: "Job update", synthesiser: "Drafting",
  critic: "Reasoning review", audit_gate: "Audit", release: "Release", release_gate: "Release", renderer: "Answer rendering", finalise: "Completion",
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
export function figureName(recorded: string) {
  const label = recorded.replace(/\(([A-Z]+(?:_[A-Z]+)*), /g, (_all, product: string) => `(${productName(product)}, `);
  const [, id, subject] = /^([a-z_]+\.[a-z_.]+)(?: \((.*)\))?$/.exec(label) ?? [];
  if (!id) return label;
  if (figures[id] && subject) return `${figures[id]} ${subject}`;
  return titleCase(id.split(".").slice(1).join(" ").replace(/^(sequential|rank_drivers|check_sum|bite|kink_locator) /, "")) + (subject ? `: ${subject}` : "");
}
const contents: Record<string, string> = {
  aggregate: "Totals by step", seriatim: "Policy results", policy_month: "Results by policy month",
  IFRS17_group: "IFRS 17 groups", IFRS17_policy: "IFRS 17 policies",
};
/** A result table by what it holds: `UNIT_LINKED_Base_aggregate_output` is Unit Linked totals by step · Base. */
export function tableName(name: string) {
  if (/^cases_impact$/i.test(name)) return "Case impacts";
  if (/^IFRS17_rollforward$/i.test(name)) return "IFRS 17 roll-forward";
  const [folder, file] = name.includes("/") ? name.split("/", 2) : ["", name];
  const [, product, kase, kind] = /^((?:\{product\}|[A-Z]+(?:_[A-Z]+)*))_(?:(.+)_)?(aggregate|seriatim|policy_month|IFRS17_group|IFRS17_policy)_output$/.exec(file) ?? [];
  if (!product) return titleCase(name);
  const what = product.startsWith("{") ? contents[kind] : `${productName(product)}: ${inside(contents[kind])}`;
  const place = [...new Set([folder, kase === "{case}" ? "" : kase])].filter(Boolean).map((part) => runTypes[part] ?? titleCase(part));
  return [what, ...place].join(" · ");
}

const methods: Record<string, string> = {
  "movement.attribute": "Movement split by policy group", "attribution.delta": "Difference between two figures",
  "attribution.pct_change": "Percentage change between two figures", "attribution.sequential": "Movement split into steps",
  "attribution.rank_drivers": "Drivers ranked by size", "attribution.check_sum": "Sum checked against the total",
  "floors.bite": "Reserve held back by the floors", "ratios.book_ratio": "Ratio of two totals",
  "crossbasis.bridge": "Bridge between two bases", "sensitivity.directional": "Change under one shock",
  "sensitivity.asymmetry_ratio": "Upward change against downward change", "sensitivity.convexity": "Curvature across the shocks",
  "sensitivity.effective_duration": "Slope across the shocks", "sensitivity.kink_locator": "Shock where the slope changes most",
};
/** How a figure was made, in words. The recorded query or function call shows below it. */
export function methodName(recipe: string) {
  if (/^\s*(select|with)\b/i.test(recipe)) return "Read from the run's results";
  const id = recipe.split(/[\s{(]/, 1)[0].split(".").slice(-2).join(".");
  return methods[id] ?? titleCase(id.split(".").at(-1) ?? id);
}

const fields: Record<string, string> = {
  evidence_ids: "Figures used", run_ids: "Runs", run_a: "First run", run_b: "Second run", min_cell: "Smallest group shown",
  top_n: "Largest groups shown", params: "Options", spec: "Run specification", spec_sha256: "Specification SHA-256",
  Products_to_run: "Products to run", Output_seriatim_cf_flag: "Write per-policy cash flows", policy_filter: "Policy filter",
  logical_name: "File", path: "Location", sha256: "SHA-256", output: "Part of the result",
  output_detail: "Level of detail", reproduce_official: "Reproduce the official run first", override: "Assumption change", request_id: "Request", task_id: "Task", basis: "Basis",
};
/** The name of a setting, argument or event field in words. */
export const fieldName = (name: string) => fields[name] ??
  readable(name).replace(/\bid\b/gi, "ID").replace(/\brollforward\b/, "roll-forward");
/** Its value in words where it is a choice from a list; anything else as recorded. */
export function fieldText(name: string, value: string) {
  if (/^products?(_to_run)?$/i.test(name)) return productName(value);
  if (name === "tool") return toolName(value);
  if (/^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$/.test(value) && name === "column") return columnLabel(value);
  if (/^run_type$/i.test(name)) return runTypeName(value);
  return /^[a-z]+(_[a-z]+)*$/.test(value) ? titleCase(value) : value;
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
