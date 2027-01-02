// The studio server's JSON shapes (src/avk/ui/studio/server.py and avk.runs.workbench).

export type Cell = string | number | boolean | null;

export interface FieldInfo {
  name: string;
  kind: string;
  meaning: string;
  allowed: number[] | null;
  minimum: number | null;
  maximum: number | null;
  minimum_open: boolean;
  maximum_open: boolean;
}

export interface TableInfo {
  name: string;
  category: string;
  kinds: string[];
  units: string[];
  columns: string[];
  format: string | null;
  fields: FieldInfo[];
}

export interface OutputColumn {
  name: string;
  source: string;
  basis: string | null;
  component: string;
  definition: string;
  location: string;
}

export interface ProductInfo {
  code: string;
  label: string;
  made_from: string;
  family: "protection" | "rider" | "savings";
  measurement_model: string;
  bases: string[];
  policy_table: string;
  companion_tables: string[];
  optional_companion_tables: string[];
  parameter_column: string;
  parameters: string[];
  parameter_defaults: Record<string, number>;
  supported_shocks: string[];
  tables: TableInfo[];
  outputs: OutputColumn[];
  seriatim: string[];
  headline_metrics: string[];
  /** The projection step each column of the policy output stands at. */
  seriatim_steps?: Record<string, number>;
  headline_step: number;
  run_types: string[];
}

export interface Health {
  version: string;
  home: string;
  demo_products: string[];
  time: string;
}

export interface Workspace {
  id: string;
  name: string;
  folder: string;
  created: string;
  origin: string;
  note: string;
  /** The imported book this one continues, such as the list of the month before. */
  follows?: string;
}

export interface RunFileInfo {
  file: string;
  version: 1 | 2 | null;
  run_type: string | null;
  products: string[];
  valuation_date: string | null;
  cases: boolean;
  roll_forward: boolean;
  /** Why the file cannot be used, or null. */
  problem: string | null;
}

export interface InputInfo {
  name: string;
  source: string;
  path: string | null;
  format: string | null;
  exists: boolean;
  category: string;
  products: string[];
}

export interface Description {
  path: string;
  settings: Record<string, unknown>;
  raw: Record<string, unknown>;
  version: 1 | 2;
  /** The file's own keys under one set of names, whichever version it is written in. */
  declared: Record<string, unknown>;
  setting_files?: string[];
  inputs: InputInfo[];
  scenarios: InputInfo | null;
  products: string[];
}

export interface TablePage {
  /** A total over rows in several currencies has no value: `currencies` names them. */
  totals?: Record<string, { value: number | null; missing: number; currencies?: string[] }>;
  scenarios?: (string | null)[];
  columns: string[];
  all_columns: string[];
  dtypes: Record<string, "int" | "float" | "bool" | "text">;
  total: number;
  offset: number;
  rows: Cell[][];
  editable?: boolean;
  path?: string;
  /** The policy identifier column, as the table spells it. */
  identifier?: string | null;
}

export interface PolicyIds {
  identifier: string;
  total: number;
  matched: number;
  ids: string[];
  /** True when `ids` holds only the first of the matches. */
  sample: boolean;
}

export interface SessionInfo {
  id: string;
  state: "new" | "active" | "ended";
  expires_at: string;
  time: string;
  drafts: { workspace: string; run_file: string; revision: number; updated: string }[];
}

export interface DraftAnswer<T> {
  draft: T | null;
  revision: number;
  updated: string | null;
  expires_at: string;
}

export interface ColumnSummary {
  name: string;
  dtype: string;
  distinct: number;
  minimum?: number | null;
  maximum?: number | null;
  total?: number | null;
  values?: [string | null, number][];
}

export interface TableEdit {
  columns: string[];
  rows: Cell[][];
}

export interface Setup {
  workspace: string;
  run_file: string;
  label: string;
  settings: Record<string, unknown>;
  parameters: Record<string, Record<string, number>>;
  tables: Record<string, TableEdit>;
  files: Record<string, TableEdit>;
  policies: string[] | null;
}

export type JobStatus = "queued" | "running" | "completed" | "failed" | "stopped" | "interrupted";

export interface Job {
  id: string;
  kind: string;
  label: string;
  status: JobStatus;
  stage: string;
  created: string;
  started: string;
  finished: string;
  seconds: number;
  run_id: string;
  error: string;
  message: string;
  result?: Record<string, unknown> & { ok: boolean };
  log?: string;
}

export interface RunMeta {
  id: string;
  label: string;
  workspace: string;
  run_file: string;
  created: string;
  run_type: string;
  products: string[];
  valuation_date: string;
  status: JobStatus;
  stage: string;
  job: string;
  started: string;
  finished: string;
  error: string;
  seconds: number;
  files: string[];
  notes: string[];
  kernels: Record<string, string>;
  changes: number;
  policies: number | null;
  /** The scope the run was started with; empty in runs of earlier studios. */
  digest: string;
  approved: { by?: string; at?: string };
  rerun_of: string;
  currency: string | null;
  policy_months: number;
}

export interface Change {
  kind: "setting" | "parameter" | "table" | "file" | "policies";
  name: string;
  detail: string;
}

export interface OutputFile {
  path: string;
  size: number;
  kind:
    | "impact"
    | "aggregate"
    | "seriatim"
    | "policy_month"
    | "ifrs17_group"
    | "ifrs17_policy"
    | "rollforward"
    | "table"
    | "record";
  product: string | null;
  case: string | null;
  section?: string;
}

export interface Headline {
  statistic: "single" | "weighted" | "unavailable";
  measure: string | null;
  reason: string | null;
  file: string;
  product: string;
  case: string;
  step: number;
  scenarios: number;
  values: Record<string, number | null>;
}

export interface MeasureInfo {
  kind: string;
  units: string;
  sign: string;
  aggregation: string;
  evidence: string;
}

export interface PairCheck {
  aspect: string;
  status: "same" | "differs" | "unknown";
  effect: "" | "review" | "info" | "block";
  a: string | null;
  b: string | null;
  detail: string;
}

export interface RunPair {
  checks: PairCheck[];
  review: number;
  /** Whether the two runs' amounts cannot be subtracted at all. */
  blocked: boolean;
  /** Identifies this ordered pair of scopes; null when a record predates them. */
  digest: string | null;
}

export interface PolicyComparison {
  measure?: MeasureInfo | null;
  step: number | null;
  headline_step: number;
  column: string;
  scenario: string | null;
  scenarios: string[];
  paths_only_a: number;
  paths_only_b: number;
  additive: boolean;
  matched: number;
  only_a: number;
  only_b: number;
  missing_a: number;
  missing_b: number;
  total_a: number | null;
  total_b: number | null;
  bridge: { matched: number; entered: number; exited: number } | null;
  rows: { id: string; a: number | null; b: number | null; diff: number | null; status: "matched" | "only_a" | "only_b" }[];
}

export interface VerificationRow {
  policy: string;
  status: string;
  checks: number;
  largest: number | null;
  largest_check: string;
  workbook_status: string | null;
  failures: { check: string; basis: string; error: number | null; first: string }[];
}

export interface AuditRecord {
  id: string;
  file: string;
  created: string;
  product: string;
  note: string;
  status: JobStatus;
  stage?: string;
  seconds?: number;
  error?: string;
  request: {
    policies: string[];
    first: number | null;
    product: string | null;
    scenario: string | null;
    basis: string | null;
    case: string | null;
    reference: string;
    verify: string;
  };
  result?: {
    path: string;
    code: string;
    scenario: string;
    scenario_count: number;
    case: string | null;
    basis: string | null;
    reconciled_with: string | null;
    policies: number;
    columns: number;
    months: number;
    formulas: number;
    reference_mode: string;
    reference_columns: number;
    verification: {
      engine: string;
      ok: boolean;
      seconds: number;
      notes: string[];
      results: VerificationRow[];
    } | null;
  } | null;
}

export interface RunDetail {
  run: RunMeta;
  changes: Change[];
  setup: Setup;
  run_file: Record<string, unknown>;
  record: Record<string, unknown> | null;
  files: OutputFile[];
  headline: Headline[];
  audits: AuditRecord[];
  /** What differs between the approved scope and the one a refused run found. */
  drift: string[];
}
