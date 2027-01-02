export function comparisonText(value: number | null, unit: "rate" | "seconds" | "count" | "tokens") {
  if (value === null) return "—";
  if (unit === "rate") return new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 2 }).format(value);
  if (unit === "seconds") return `${value} s`;
  return String(value);
}

export function change(before: string | null, after: string | null) {
  return before === after ? before ?? "—" : `${before ?? "—"} → ${after ?? "—"}`;
}
