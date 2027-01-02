import type { TuningGroup, TuningValue } from "@/agents/types";

export function tuningValue(value: TuningValue): string {
  if (value === null) return "Not configured";
  if (typeof value === "object") return value.map(String).join(", ") || "None";
  return String(value);
}

export function filterTuning(groups: readonly TuningGroup[], query: string): TuningGroup[] {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return groups.flatMap((group) => {
    const items = group.items.filter((item) => {
      const content = [group.name, item.name, tuningValue(item.value), item.source, item.affects, item.plan_section]
        .join(" ").toLowerCase();
      return terms.every((term) => content.includes(term));
    });
    return items.length ? [{ ...group, items }] : [];
  });
}
