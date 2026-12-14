/** Online quality display and §14 threshold comparison. */
import type { OnlineMetricRate, OnlineQueueItem, OnlineReason } from "@/api/types";

export const reasonLabels: Record<OnlineReason, string> = {
  numeric_fidelity: "Numeric fidelity",
  traceability: "Traceability",
  privacy: "Privacy",
  citation_validity: "Citation validity",
  latency: "Latency budget",
  model_tokens: "Model token budget",
  sampled_for_review: "Sampled for review",
};

const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 2 });

export function rateLabel(rate: number | null) {
  return rate === null ? "—" : percent.format(rate);
}

export function metricStatus({ rate, threshold }: OnlineMetricRate) {
  if (rate === null) return "unavailable";
  // For latency and tokens, passing already means meeting the question class's budget.
  return rate >= (threshold ?? 1) ? "met" : "below";
}

export function onlineItems(items: OnlineQueueItem[], filter: OnlineReason | "") {
  return items.filter((item) => !filter || item.reasons.includes(filter))
    .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) ||
      a.answer_id.localeCompare(b.answer_id));
}
