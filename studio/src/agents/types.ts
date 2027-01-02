/** Service wire models from agentic/docs/interfaces.md §§7–8 and avk_agents.schemas. */
export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Fields = Record<string, Json>;
export type TuningScalar = string | boolean | number | null;
export type TuningValue = TuningScalar | readonly TuningScalar[];
export interface TuningItem {
  readonly name: string;
  readonly value: TuningValue;
  readonly source: string;
  readonly affects: string;
  readonly plan_section: string;
}
export interface TuningGroup {
  readonly name: string;
  readonly items: readonly TuningItem[];
}
export interface TuningView {
  readonly groups: readonly TuningGroup[];
}
export type Role = "viewer" | "requester" | "reviewer" | "admin";
export type Identity = { user: string; role: Role };
export type Verdict = "pass" | "qualified" | "fail";
export type Status = "running" | "awaiting_human" | "answered" | "insufficient_evidence" | "refused" | "failed";
export type Agent = "aoc" | "cross_basis" | "sensitivity" | "data_analyst" | "methodology";
export type Compute = "none" | "light" | "standard" | "heavy";
export type RunType = "Valuation" | "Sensitivities" | "StressCapital" | "IFRS17" | "TechnicalProvisions" | "SolvencyII" | "USReserves" | "USAnnuityReserves" | "USGAAP";
export type Unit = "currency" | "fraction" | "percent_points" | "basis_points" | "lives" | "count" | "months" | "ratio" | "duration";
export type Basis = "reserving" | "be" | "mc" | "ifrs_current" | "ifrs_locked" | "none";
export type Scope = "engine" | "product" | "regulation" | "governance" | "design_log";

export interface InputDigest { logical_name: string | null; path: string; sha256: string | null }
export interface Provenance {
  run_ids: string[]; source_files: InputDigest[];
  query_sql?: string | null; query_sha256?: string | null;
  function?: string | null; function_version?: string | null;
  arguments_sha256?: string | null; parents?: string[]; arguments?: Fields | null;
  tool: string; computed_at: string; result_sha256: string;
}
export interface EvidenceItem {
  evidence_id: string; label: string; measure: string | null; basis?: Basis;
  step?: number | null; filters?: Record<string, string>; unit: Unit;
  sign_convention: string; shape: "scalar" | "vector" | "table";
  value?: number | null; vector?: (number | null)[] | null; table_ref?: string | null;
  provenance: Provenance;
}
export interface Appendix {
  evidence_id: string; label: string; formatted: string; run_ids: string[];
  templates?: string[]; valuation_dates?: string[]; assumption_sets?: string[];
  engine_versions?: string[]; kernel_identities?: string[];
  query_or_function: string; source_digests?: string[];
}
export interface EvidenceDetail { item: EvidenceItem; appendix: Appendix }
export interface Passage {
  passage_id: string; doc_id: string; path: string; anchor: string; commit: string | null;
  heading: string; text: string; doc_type: Scope; regime?: "solvency_ii" | "ifrs17" | null;
  product?: string | null; score?: number;
}
export interface Draft { markdown: string; finding_ids?: string[]; caveats?: string[] }
export interface PlanTask {
  id: string; agent: Agent; objective: string; inputs?: Record<string, string>;
  depends_on?: string[]; compute?: Compute; expected_evidence?: string[];
}
export interface Plan { interpretation: string; tasks: PlanTask[]; stop_conditions?: string[] }
export interface TaskResult {
  task_id: string; agent: Agent; status: "done" | "failed" | "skipped" | "awaiting_job";
  evidence_ids?: string[]; finding_ids?: string[]; tool_calls?: number;
  error?: string | null; job_ids?: string[];
}
export interface Finding {
  finding_id: string; task_id: string; agent: Agent; statement: string;
  evidence_ids?: string[]; citations?: string[];
  kind?: "movement" | "driver" | "identity" | "mechanism" | "asymmetry" | "definition" | "caveat";
  direction?: "increase" | "decrease" | "none" | null; rank?: number | null;
}
export type CheckId = "A1" | "A2" | "A3" | "A4" | "A5" | "A6" | "A7" | "A8" | "A9" | "A10" | "critic";
export interface AuditCheck { check: CheckId; passed: boolean; detail: string; offending?: string[] }
export interface AuditReport {
  verdict: Verdict; checks: AuditCheck[]; caveats?: string[]; attempt?: number; render_sha256?: string | null;
}
export type Decision = "approve" | "edit" | "reject" | "release" | "return_for_rework" | "choice";
export type InterruptKind = "clarify_scope" | "approve_compute" | "approve_override" | "release_answer" | "job_running";
export interface ApprovalRecord {
  interrupt: InterruptKind; decision: Decision; decided_by: string; role: string; decided_at: string;
  spec_sha256?: string | null; approval_token?: string | null; note?: string | null;
}
export interface AnswerRecord {
  answer_id: string; thread_id: string; question: string; user_id: string;
  status: Status; verdict: Verdict | null; markdown: string; draft_sha256: string; draft?: Draft | null;
  evidence_ids: string[]; appendix: Appendix[]; citations: string[]; approvals: ApprovalRecord[];
  audit: AuditReport | null; prompt_hashes?: Record<string, string>; models?: Record<string, string>;
  tool_versions?: Record<string, string>; created_at: string; extra?: Fields & { selection?: AnswerSelection | null };
}
export type SelectionSource = "request" | "thread" | "question" | "clarified";
export type RunSelection = {
  kind: "run_pair"; product: string; opening_run_id: string; closing_run_id: string;
  workspace_id?: string | null; measure?: string | null; basis?: string | null;
  opening_fingerprint?: string | null; closing_fingerprint?: string | null;
};
export type SelectedRun = {
  run_id: string; run_type: RunType; valuation_date: string;
  template_id?: string | null; fingerprint: string;
};
export type BoundSelection = {
  selection: RunSelection; opening: SelectedRun; closing: SelectedRun;
  source: SelectionSource; digest: string;
};
export type AnswerSelection = {
  product: string | null; run_ids: Record<string, string>; dates: Record<string, string>;
  digest: string | null; source: SelectionSource | "latest";
};
export interface AskRequest {
  question: string; thread_id?: string | null; tags?: string[]; selection?: RunSelection | null;
}
export interface ThreadSummary {
  thread_id: string; question: string; status: Status; verdict?: Verdict | null;
  created_at: string; updated_at: string; user_id: string;
}
export type EventKind = "status" | "node_started" | "node_finished" | "scope" | "plan" | "tool_call" |
  "tool_result" | "evidence" | "finding" | "job" | "interrupt" | "audit" | "draft" | "answer" | "error";
export interface ThreadEvent {
  seq: number; thread_id: string; at: string; kind: EventKind; node?: string | null;
  message: string; payload?: Fields;
}
export interface PendingInterrupt {
  interrupt_id: string; thread_id: string; kind: InterruptKind; title: string;
  payload: Fields; allowed_decisions: string[]; required_role?: "requester" | "reviewer"; created_at: string;
}
export interface ResumeRequest { interrupt_id: string; decision: Decision; value?: Fields; note?: string | null }
export interface JobView {
  job_id: string; task_id: string | null; state: string; stage: string | null;
  run_ids: string[]; elapsed_seconds: number; estimate_seconds?: number | null; error?: string | null;
}
export interface ThreadView {
  summary: ThreadSummary; selection?: BoundSelection | null; scope?: Fields; plan?: Plan | null; task_results?: TaskResult[];
  findings?: Finding[]; evidence?: EvidenceItem[]; approvals?: ApprovalRecord[]; jobs?: JobView[];
  draft?: Draft | null; audit?: AuditReport | null; answer?: AnswerRecord | null; pending?: PendingInterrupt[];
}
export interface ServerInfo {
  name: string; version: string; tools: string[]; transport: "in_process" | "stdio" | "http";
}
export interface ProductCapabilities {
  run_types: RunType[]; native_cases: boolean; supported_shocks: string[];
  bases: ("reserving" | "be" | "mc")[]; ifrs17_model: "GMM" | "VFA" | null;
  capital_step: number | null; seriatim_step: number; case_impact_metrics: string[];
}
export interface CapabilityMatrix { products: Record<string, ProductCapabilities> }
export interface ServiceInfo {
  version: string; engine_version: string; engine_build: string | null;
  model_provider: "anthropic" | "offline"; models: Record<string, string>; servers: ServerInfo[];
  runs: number; workspace_id?: string; capabilities?: CapabilityMatrix | null; user?: Fields;
}
interface RunBase { run_id: string; run_type: RunType; products: string[]; cases: string[] }
export interface EngineRun extends RunBase {
  valuation_date: string; status: "completed" | "failed"; engine_version: string; engine_build: string;
  engine_commit: string | null; kernel_identities: Record<string, string>; spec_sha256: string;
  config_sha256: string; assumption_set_id: string | null; inputs: InputDigest[]; stresses: string[];
  purpose: string; parent_run_ids?: string[]; created_at: string;
  template_id?: string | null; template_lineage?: string | null;
}
export interface SavedRun extends RunBase {
  kind: "saved_reference"; mode: string; source: string; reference: string;
  seed: number; policies: number; manifest_sha256: string; files: InputDigest[];
}
export type Run = EngineRun | SavedRun;
/** The finished runs of the studio around the service that the agents cannot read. */
export interface StudioRuns { left_out: { name: string; reason: string }[]; reading: boolean }
export interface RunFilters {
  product?: string; run_type?: RunType; valuation_date_from?: string; valuation_date_to?: string;
  template_id?: string; kind?: "engine_run" | "saved_reference"; limit?: number;
}
export interface ColumnInfo {
  name: string; dtype: string; tolerance_class: string; unit?: string | null;
  sign_convention?: string | null; measures?: string[];
}
export interface TableInfo { name: string; view: string; rows: number; sha256: string; columns: ColumnInfo[] }
export interface RunDescription {
  run_id: string; kind: "engine_run" | "saved_reference"; run_type: RunType; products: string[];
  valuation_date: string | null; status: string; tables: TableInfo[]; settings?: Fields;
  /** Case to product to recorded currency; a case without its own has those of Base. */
  currencies?: Record<string, Record<string, string | null>>;
}
/** The catalogue projection in interfaces §4.1, with optional registry metadata. */
export interface Measure {
  key: string; product?: string | null; products?: string[] | "any"; label?: string;
  table?: string | null; column?: string | null; unit: Unit; sign: string;
  step?: number | "capital_step" | null; doc: string; description?: string; run_types?: RunType[];
  kind?: "column" | "derived" | "ratio" | "bridge"; basis?: Basis;
}
export interface ComparisonRequest { run_a: string; run_b: string; measures: string[]; group_by: string[] }
export interface ComparisonRow {
  measure: string; keys?: Record<string, string>; a: EvidenceItem; b: EvidenceItem; delta: EvidenceItem;
  parity: { verdict: "identical" | "within_tolerance" | "different"; tolerance_class: string;
    max_abs_diff: number; allowed: number };
}
export interface ComparisonResult {
  run_a: string; run_b: string; comparable: boolean; comparability_notes?: string[]; rows: ComparisonRow[];
}
export interface BridgeStep { name: string; value: number }
export interface Waterfall {
  run_id: string; measure: string; balance: string; group_by: string[]; steps: EvidenceItem[];
  groups: { keys: Record<string, string>; rows: number; steps: BridgeStep[];
    residual: number; allowed: number; closes: boolean }[];
  closes: boolean; max_residual: number; rows: number; max_row_residual: number;
  release_sign: string; release_sign_holds: boolean; release_sign_violations: number;
}
export interface CostEstimate {
  compute_class: Exclude<Compute, "none">; projections: number; policy_months: number;
  estimated_seconds: number; cold_compile_risk: boolean;
  requires_approval_by: "none" | "requester" | "reviewer"; basis: string;
}

export interface ExplorerPair { product: string; run_a: string; run_b: string }
export interface BasisRow {
  basis: string; measure: string; label: string; column: string | null;
  opening: EvidenceItem | null; closing: EvidenceItem | null; movement: EvidenceItem | null;
  percentage: EvidenceItem | null; note: string | null; per_policy?: boolean;
}
export interface BasesView extends ExplorerPair { rows: BasisRow[] }
export interface ShockPoint { case: string; shock: number | null; run_id: string; change: EvidenceItem }
export interface SensitivityPair {
  size: number; up: EvidenceItem; down: EvidenceItem; ratio: EvidenceItem | null;
  convexity: EvidenceItem | null; duration: EvidenceItem | null;
}
export interface SensitivitySeries {
  basis: string; measure: string; label: string; column: string | null; base: EvidenceItem;
  points: ShockPoint[]; pairs: SensitivityPair[];
}
export interface Ladder {
  id: string; label: string; risk: string; mode: "additive" | "multiplicative" | "categorical";
  series: SensitivitySeries[];
}
export interface LaddersView { product: string; ladders: Ladder[] }
export interface MovementStep { name: string; evidence: EvidenceItem; column?: string | null }
export interface MovementBridge {
  basis: string; measure: string; label: string; steps: MovementStep[];
  residual: EvidenceItem | null; closes: boolean | null;
}
export interface MovementView extends ExplorerPair { bridges: MovementBridge[] }

export type ExperimentTarget = "world" | "workspace" | "planted_books" | "asymmetry_books";
export interface ExperimentSpec {
  name: string;
  targets: ExperimentTarget[];
  overrides: { setting: string; value: string | number | string[] }[];
}
export interface ExperimentRequest {
  spec: ExperimentSpec;
  prompt_files: { filename: string; text: string }[];
}
export interface ExperimentSummary {
  id: string;
  name: string;
  status: "running" | "completed" | "failed";
  targets: ExperimentTarget[];
  error: string | null;
}
export interface ExperimentOption {
  setting: string;
  label: string;
  kind: "integer" | "number" | "text" | "prompt" | "subset";
  minimum: number | null;
  maximum: number | null;
  choices: string[];
}
export interface ExperimentCatalog {
  experiments: ExperimentSummary[];
  settings: ExperimentOption[];
  targets: ExperimentTarget[];
}
export interface ExperimentMetric {
  name: string;
  unit: "rate" | "seconds" | "count" | "tokens";
  baseline: number | null;
  variant: number | null;
  threshold: number | null;
  rule: ">=" | "<=" | "<";
  no_regression: boolean | null;
}
export interface ExperimentObservation {
  status: string;
  expectation_met: boolean;
  audit_verdict: string | null;
  seconds: number;
  tokens: number | null;
  problems: string[];
}
export interface PairwiseReport {
  commit: string;
  dataset_digest: string;
  targets: ExperimentTarget[];
  metrics: ExperimentMetric[];
  examples: {
    id: string;
    target: ExperimentTarget;
    baseline: ExperimentObservation;
    variant: ExperimentObservation;
  }[];
  no_regression: boolean;
  narrative_quality: "not judged offline" | "not judged";
  inactive_settings: string[];
}
export interface Promotion { file: string; diff: string }
export interface ExperimentDetail {
  summary: ExperimentSummary;
  spec: ExperimentSpec;
  pairwise: PairwiseReport | null;
  promotion: Promotion[];
}
/** Reviewer workbench (WP14; avk_agents.schemas.review, interfaces §7). */
export type ReviewVerdict = "sign_off" | "sign_off_with_comments" | "reject";
export type FailureCategory =
  "wrong_number" | "wrong_driver" | "missing_caveat" | "over_claim" | "misread_question" | "other";
export type ReviewFlag = "audit_qualified" | "critic_downgrade" | "privacy_warning" | "citation_warning";
export type QueueSection = "review" | "annotation" | "reviewed";
export interface RubricScores { clarity: number; caveats: number; no_over_claiming: number; overall: number }
export interface ReviewRequest {
  answer_id: string; answer_sha256: string; verdict: ReviewVerdict; scores: RubricScores;
  comment?: string; failure?: FailureCategory | null;
}
export interface ReviewRecord extends Required<ReviewRequest> {
  review_id: string; thread_id: string; requester_id: string; reviewer_id: string; role: Role;
  created_at: string; supersedes: string | null;
}
export interface ReviewQueueItem {
  answer_id: string; answer_sha256: string; thread_id: string; question: string; requester_id: string;
  status: string; verdict: Verdict | null; created_at: string; section: QueueSection;
  flags: ReviewFlag[]; current: ReviewRecord | null; reviews: number;
}
export interface ReviewQueue { items: ReviewQueueItem[]; released: number; reviewed: number; signed_off: number }
export type OnlineMetric =
  | "numeric_fidelity" | "traceability" | "privacy" | "citation_validity" | "latency" | "model_tokens";
export type OnlineReason = OnlineMetric | "sampled_for_review";
export interface OnlineMetricRate {
  passed: number;
  total: number;
  rate: number | null;
  /** The release threshold; null for latency and model tokens, judged by class budgets. */
  threshold: number | null;
  /** Latency and model tokens: every question class's median meets its §14 budget. */
  within_budget: boolean | null;
}
export interface OnlineScores {
  window: number;
  scored: number;
  not_scored: number;
  metrics: Record<OnlineMetric, OnlineMetricRate>;
}
export interface OnlineQueueItem extends ReviewQueueItem {
  reasons: OnlineReason[];
}
export interface OnlineQueue {
  waiting: number;
  items: OnlineQueueItem[];
}
