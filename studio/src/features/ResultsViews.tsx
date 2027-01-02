import { useAssistantStatus } from "@/api/assistant";
import { Segmented } from "@/components/ui";
import { navigate } from "@/shell/router";

/** One run, or the runs of the agents on charts. Shown where the studio runs with the agents. */
export function ResultsViews({ view }: { view: "run" | "explore" }) {
  if (!useAssistantStatus()) return null;
  return <Segmented label="What to show of the results" value={view} onChange={(next) => navigate("results", next === "explore" ? { explore: "" } : {})} options={[["run", "One run"], ["explore", "Explore"]]} />;
}
