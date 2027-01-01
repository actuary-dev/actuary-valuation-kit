/** Presentation-only formats matching governance/render.py (plan §8.6). */
import type { EvidenceItem, Unit } from "@/agents/types";

export function number(value: number, decimals = 0) {
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals,
    roundingMode: "halfEven",
  } as Intl.NumberFormatOptions).format(value);
}

export type EvidenceFormat = "money" | "money_k" | "money_m" | "pct" | "bp" | "ratio" | "number" | "count" | "raw";
function scale(value: number, shift: number) {
  const [significand, exponent = "0"] = String(value).split("e");
  return Number(`${significand}e${Number(exponent) + shift}`);
}
const byUnit: Record<Unit, EvidenceFormat> = {
  currency: "money", fraction: "pct", percent_points: "pct", basis_points: "bp",
  lives: "count", count: "count", months: "count", ratio: "ratio", duration: "number",
};
export function formatValue(
  item: Pick<EvidenceItem, "unit" | "value">, fmt = byUnit[item.unit], precision = 2,
) {
  const { value, unit } = item;
  if (value == null || !Number.isFinite(value)) return "—";
  switch (fmt) {
    case "money": return number(value, precision);
    case "money_k": return `${number(scale(value, -3), precision)}k`;
    case "money_m": return `${number(scale(value, -6), precision)}m`;
    case "pct": return `${number(scale(value, unit === "fraction" ? 2 : unit === "basis_points" ? -2 : 0), 2)}%`;
    case "bp": return `${number(scale(value, unit === "fraction" ? 4 : unit === "percent_points" ? 2 : 0), 2)} bp`;
    case "ratio": return `${number(value, precision)}×`;
    case "number": return number(value, precision);
    case "count": return `${number(value, unit === "months" && !Number.isInteger(value) ? precision : 0)}${unit === "months" ? " months" : ""}`;
    case "raw": return String(value);
  }
}
/** A unit as a reader writes it: amounts are in the run's currency, or in $ when it records none. */
export const unitName = (unit: string, currency = "$") => ({ currency, fraction: "%", percent_points: "Percentage points" })[unit] ?? titleCase(unit);
export const titleCase = (value: string) => value.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
export const productName = (value: string) => value.toLowerCase().split("_")
  .map((word) => word.charAt(0).toUpperCase() + word.slice(1)).join(" ");
export const dateTime = (value: string) => new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
}).format(new Date(value));
export const eventTime = (value: string) => new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "UTC",
}).format(new Date(value));

export function downloadJson(name: string, value: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2) + "\n"], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
