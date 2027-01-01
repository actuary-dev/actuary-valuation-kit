/** Online quality: pass rates against the §14 thresholds and the annotation queue (plan §14). */
import type { OnlineMetricRate, OnlineQueueItem, OnlineReason } from "@/agents/types";

export const reasonLabels: Record<OnlineReason, string> = {
  numeric_fidelity: "Numeric fidelity",
  traceability: "Traceability",
  privacy: "Privacy",
  citation_validity: "Citation validity",
  latency: "Latency budget",
  model_tokens: "Model token budget",
  sampled_for_review: "Sampled for review",
};

export type MetricStatus = "unavailable" | "met" | "below";

const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 2 });

export function rateLabel(rate: number | null) {
  return rate === null ? "—" : percent.format(rate);
}

/**
 * A metric against its §14 target. A rate metric meets its threshold when passed / total is at
 * least the threshold (compared on the counts, so 19 of 20 meets 0.95 exactly). Latency and
 * model tokens have no rate threshold: §14 bounds each question class's median, which the
 * service judges as `within_budget`.
 */
export function metricStatus({ passed, total, threshold, within_budget }: OnlineMetricRate): MetricStatus {
  if (total === 0) return "unavailable";
  if (threshold === null) {
    if (within_budget === null) return "unavailable";
    return within_budget ? "met" : "below";
  }
  return passed >= threshold * total - 1e-9 ? "met" : "below";
}

export function thresholdLabel({ threshold }: OnlineMetricRate) {
  return threshold === null ? "Class median within budget" : rateLabel(threshold);
}

/** Queue items with the chosen reason (all when none), oldest release first. */
export function onlineItems(items: OnlineQueueItem[], filter: OnlineReason | "") {
  return items.filter((item) => !filter || item.reasons.includes(filter))
    .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) ||
      a.answer_id.localeCompare(b.answer_id));
}
