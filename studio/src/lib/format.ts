import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import book from "../../../src/avk/outputs/labels.json";

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));

const grouped = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
const whole = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });

/** Amounts with thousands separators; small or fractional values keep their precision. */
export function fmtNumber(value: unknown, digits?: number): string {
  if (value === null || value === undefined || value === "") return "–";
  const number = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(number)) return String(value);
  if (digits !== undefined)
    return new Intl.NumberFormat("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: digits }).format(number);
  const size = Math.abs(number);
  if (size === 0) return "0";
  if (Number.isInteger(number) && size < 1e15) return whole.format(number);
  if (size >= 1000) return grouped.format(number);
  if (size >= 1) return number.toLocaleString("en-GB", { maximumFractionDigits: 4 });
  if (size >= 1e-4) return number.toLocaleString("en-GB", { maximumSignificantDigits: 6 });
  return number.toExponential(4);
}

/** What stands where there is no number: a dash means zero. */
export const NONE = "n/a";

/** A number to read: zero as a dash and a negative in brackets, as in AVK's workbooks. */
export function fmtCell(value: unknown, format: (value: number) => string = fmtNumber): string {
  if (value === null || value === undefined || value === "") return NONE;
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value);
  if (number === 0) return "–";
  return number < 0 ? `(${format(-number)})` : format(number);
}

/** One number of decimals for a whole column, from its largest value, so that digits align. */
export function columnFormat(values: unknown[]): (value: number) => string {
  const numbers = values.filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  const largest = numbers.reduce((most, value) => Math.max(most, Math.abs(value)), 0);
  const digits = numbers.every(Number.isInteger) ? 0 : largest >= 1000 ? 2 : largest >= 1 ? 4 : 6;
  const format = new Intl.NumberFormat("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  // A value too small for the column keeps its own digits rather than reading as nothing.
  return (value) => (value !== 0 && Math.abs(value) < 0.5 * 10 ** -digits ? value.toExponential(2) : format.format(value));
}

/** Whether a column names or places a row: policy numbers, years and steps read without separators. */
export const isCode = (column: string) => /(^|[_ ])(id|policy|number|no|code|year|yyyy|month|step|date|age|cohort|seed|term|duration)s?$/i.test(column);

/** The exact stored value, for tooltips (shortest round-trip form). */
export const exact = (value: unknown) => (value === null || value === undefined ? "" : String(value));

/** What an editor cell shows: 15 significant digits, so 0.10500000000000001 reads 0.105.
 * Editors compare typed text with this, so an untouched cell keeps its exact stored value. */
export const shown = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? String(Number(value.toPrecision(15))) : exact(value));

export function fmtCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return NONE;
  if (value === 0) return "0"; // a large figure of "–" would read as a missing one
  if (value < 0) return `(${fmtCompact(-value)})`;
  const size = value;
  if (size >= 1e9) return `${(value / 1e9).toFixed(2)}bn`;
  if (size >= 1e6) return `${(value / 1e6).toFixed(2)}m`;
  if (size >= 1e4) return `${(value / 1e3).toFixed(1)}k`;
  return fmtNumber(value, size < 10 ? 4 : 2);
}

export function fmtPct(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return NONE;
  if (value === 0) return "–";
  return value > 0 ? `+${value.toFixed(digits)}%` : `(${Math.abs(value).toFixed(digits)}%)`;
}

export function fmtBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 ** 2).toFixed(1)} MB`;
}

export function fmtTime(stamp: string): string {
  if (!stamp) return "";
  const date = new Date(stamp);
  return Number.isNaN(date.getTime()) ? stamp : date.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

/** A day written as 31 Dec 2025, from its ISO form. */
export function fmtDate(day: string, month: "short" | "long" = "short"): string {
  const date = new Date(day + "T00:00:00");
  return Number.isNaN(date.getTime()) ? day : date.toLocaleDateString("en-GB", { day: "numeric", month, year: "numeric" });
}

/** Months since year 0 at projection step 0. Step 1 is the first month after the valuation date. */
export const monthZero = (valuation: string) => Number(valuation.slice(0, 4)) * 12 + Number(valuation.slice(5, 7)) - 1;

export function fmtMonth(valuation: string, step: number): string {
  const at = monthZero(valuation) + step;
  return at > 12 * 100 && Number.isFinite(at) ? new Date(Math.floor(at / 12), at % 12, 1).toLocaleDateString("en-GB", { month: "short", year: "numeric" }) : `month ${step}`;
}

/** When a figure stands: steps 0 and 1 both report the valuation date. */
export const fmtStep = (valuation: string, step: number, month?: "long") => (step <= 1 ? fmtDate(valuation, month) : fmtMonth(valuation, step));

/** The same without a valuation date at hand. */
export const fmtAfter = (step: number) => (step <= 1 ? "at the valuation date" : `${step - 1} ${step === 2 ? "month" : "months"} after the valuation date`);

export function fmtSeconds(seconds: number): string {
  if (!seconds) return "";
  if (seconds < 1) return "under 1 s";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
}

const RUN_TYPE_LABELS: Record<string, string> = book.run_types;
export const runTypeLabel = (runType: string) => RUN_TYPE_LABELS[runType] ?? runType;

export function download(name: string, text: BlobPart, type = "text/csv") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function toCsv(columns: string[], rows: unknown[][]): string {
  const quote = (value: unknown) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  return [columns.map(quote).join(","), ...rows.map((row) => row.map(quote).join(","))].join("\n") + "\n";
}

/** A small CSV parser for pasted or uploaded tables (quotes, commas, CRLF). */
export function parseCsv(text: string): { columns: string[]; rows: string[][] } {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  const body = text.replace(/^﻿/, "");
  for (let i = 0; i < body.length; i++) {
    const char = body[i];
    if (quoted) {
      if (char === '"' && body[i + 1] === '"') {
        field += '"';
        i++;
      } else if (char === '"') quoted = false;
      else field += char;
    } else if (char === '"') quoted = true;
    else if (char === "," || char === "\t") {
      row.push(field);
      field = "";
    } else if (char === "\n" || char === "\r") {
      if (char === "\r" && body[i + 1] === "\n") i++;
      row.push(field);
      if (row.some((cell) => cell !== "")) rows.push(row);
      row = [];
      field = "";
    } else field += char;
  }
  if (field !== "" || row.length) {
    row.push(field);
    if (row.some((cell) => cell !== "")) rows.push(row);
  }
  const [columns = [], ...data] = rows;
  return { columns: columns.map((c) => c.trim()), rows: data };
}

/** A shortcut as this computer's keyboard names it: Command on a Mac, Ctrl elsewhere. */
export const keys = (letter: string) => (/Mac|iPhone|iPad/.test(navigator.userAgent) ? `⌘${letter}` : `Ctrl ${letter}`);
