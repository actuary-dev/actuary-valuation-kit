import { ApiError, qs } from "./client";
import type { RunFileInfo } from "./types";

const base = "/api/import";

export type Value = string | number;
export type Choice = Value | string[];
export interface Option { value: Choice; label: string; evidence: string; suggested: Choice | null }
export interface Question {
  field: string;
  kind: "column" | "unit" | "scale" | "modal_factors" | "number_format" | "date_format"
    | "codes" | "identifier" | "constant" | "status" | "currency" | "confirm";
  options: Option[];
  suggested: Choice | null;
  reason: string;
}
export interface PolicyField {
  name: string;
  meaning: string;
  kind: string;
  required?: boolean;
  note: string;
  values: Record<string, string>;
  /** Declared by the product itself, beside the columns of the product it was made from. */
  own?: boolean;
}
/** A further table of the same book, such as the funds each policy holds. */
export interface Part { table: string; label: string; meaning: string; required: boolean; fields: PolicyField[] }
export interface Product { product: string; label: string; fields: PolicyField[]; parts?: Part[]; made_from?: string }
export interface Unavailable { product: string; label: string; reason: string }
export interface Version { id: string; name: string; version: number }
export interface SourceOptions { sheet?: string; delimiter?: string; header_row?: number; encoding?: string }
/** `table` and `book` say that the file is a further table of another import. */
export interface Proposal { product: string; options: SourceOptions; mapping?: string; table?: string; book?: string }
export interface FieldMapping {
  source: string | null;
  constant: Value | null;
  absent: boolean;
  match?: string;
  reason: string;
  unit: string | null;
  number_format?: string | null;
  scale: string | null;
  confirmed: boolean;
  codes: Record<string, Value>;
  exclude: Record<string, string>;
  modal_factors: Record<string, number>;
}
export interface Mapping {
  name: string;
  version: number;
  product: string;
  confirmed_by: string | null;
  fields: Record<string, FieldMapping>;
  unused: string[];
  reader: SourceOptions;
}
export interface Finding { severity: string; message: string; remedy?: string; action?: string }
interface Source { rows: number; blank_rows: number; columns: string[]; findings: Finding[]; samples?: Record<string, string[]> }
export interface Control { name: string; expected: number; tolerance?: number; table?: string }
export interface Check { valuation_date: string; controls: Control[] }
export interface Rows { source: number; blank: number; excluded: number; rejected: number; written: number }
export interface Total {
  field: string;
  unit: string;
  source: number;
  excluded: number;
  rejected: number;
  accepted: number;
  written: number;
  written_unit: string;
  ties: boolean;
  unreadable_rows: number;
}
export interface Preview {
  rows: Rows;
  totals: Total[];
  controls: (Control & { found: number; difference: number; ties: boolean })[];
  rejections: { rule: string; field: string; rows: number; first_row: number }[];
  exclusions: { field: string; code: string; rows: number; reason: string }[];
  findings: Finding[];
  questions: Question[];
  validation: Finding[];
  examples: { row: number; reason: string; source: Record<string, unknown>; avk: Record<string, unknown> }[];
  /** The checks of the further tables, by table. */
  parts?: Record<string, Preview>;
}
export interface BasisItem {
  name: string;
  category: string;
  meaning: string;
  file: string | null;
  present: boolean | null;
  origin: "demonstration" | "supplied" | null;
}
/** A run file whose assumptions can value the imported policies. */
export interface Basis extends RunFileInfo { workspace: string; name: string }
export interface Linked { workspace: string; run_file: string }
export interface ImportSession {
  id: string;
  name: string;
  source?: Source;
  reused?: string | null;
  /** The book of last month, when its columns are reused. */
  follows?: string | null;
  mapping?: Mapping;
  questions?: Question[];
  confirmed?: boolean;
  check?: Check | null;
  preview?: Preview | null;
  written?: { policy_file: string; fingerprint: string };
  linked?: Linked;
  /** The files of the further tables, by table. */
  parts?: Record<string, ImportSession>;
}

interface ReaderChoice {
  field: "sheet" | "delimiter" | "header_row";
  choices: Value[];
  message: string;
}

export class ReaderError extends ApiError {
  constructor(readonly decision: ReaderChoice, status: number) {
    super(decision.message, status);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(base + path, init);
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (response.ok) return body as T;
  const detail = body?.detail;
  if (detail?.field && Array.isArray(detail.choices)) throw new ReaderError(detail, response.status);
  const message = typeof detail === "string"
    ? detail.replace(/^(InputError|ConfigError): /, "")
    : Array.isArray(detail)
      ? detail.map((item) => item.loc.slice(1).join(".") + " — " + item.msg).join(". ")
      : "The import request failed. Try again.";
  throw new ApiError(message, response.status);
}

const json = <T>(path: string, body: unknown) => call<T>(path, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
const session = (id: string) => "/sessions/" + encodeURIComponent(id);

export const onboarding = {
  products: () => call<{ products: Product[]; unavailable: Unavailable[] }>("/products"),
  mappings: (product: string, table?: string) => call<{ mappings: Version[] }>("/mappings" + qs({ product, ...(table && { table }) })),
  upload: (file: File) => call<ImportSession>("/sessions" + qs({ name: file.name }), {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  }),
  fromPath: (path: string) => json<ImportSession>("/sessions/from-path", { path }),
  /** The same file once more, for a table on another sheet of the workbook. */
  again: (id: string) => json<ImportSession>(session(id) + "/again", {}),
  get: (id: string) => call<ImportSession>(session(id)),
  propose: (id: string, proposal: Proposal) => json<ImportSession>(session(id) + "/propose", proposal),
  answer: (id: string, answers: { field: string; changes: Record<string, unknown> }[]) =>
    json<ImportSession>(session(id) + "/answers", { answers }),
  confirm: (id: string, by: string, name: string) =>
    json<ImportSession>(session(id) + "/confirm", { by, name }),
  preview: (id: string, check: Check) => json<ImportSession>(session(id) + "/preview", check),
  write: (id: string, check: Check, accept_rejected: string) =>
    json<ImportSession>(session(id) + "/write", { ...check, accept_rejected }),
  bases: (product: string) => call<{ bases: Basis[] }>("/bases" + qs({ product })),
  basis: (workspace: string, file: string, product: string) =>
    call<{ items: BasisItem[] }>("/basis" + qs({ workspace, file, product })),
  use: (id: string, workspace: string, run_file: string, allow_demo_basis: boolean, allow_other_date: boolean) =>
    json<Linked>(session(id) + "/use", { workspace, run_file, allow_demo_basis, allow_other_date }),
  remove: (id: string) => call<void>(session(id), { method: "DELETE" }),
  rejected: (id: string, table?: string) => base + session(id) + "/rejected" + (table ? qs({ table }) : ""),
};
