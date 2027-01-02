import { expect, it } from "vitest";
import type { TuningGroup } from "@/agents/types";
import { filterTuning, tuningValue } from "./tuning";

const item = (name: string, source: string) => ({ name, source, value: 1, affects: "", plan_section: "8" });
const groups: TuningGroup[] = [
  { name: "Prompts", items: [item("critic.md", "prompts/critic.md"), item("intake.md", "prompts/intake.md")] },
  { name: "Evaluation", items: [item("traceability", "evals/thresholds.yaml")] },
];

it("searches across the source, setting and group with case-insensitive terms", () => {
  expect(filterTuning(groups, "  PROMPTS critic.MD ").map(({ name, items }) => [name, items.map((entry) => entry.name)])).toEqual([["Prompts", ["critic.md"]]]);
  expect(filterTuning(groups, "evals/thresholds.yaml")).toHaveLength(1);
  expect(filterTuning(groups, "no such setting")).toEqual([]);
  expect(filterTuning(groups, " ")).toEqual(groups);
});

it("keeps zero, false and the order of settings with multiple values", () => {
  expect(tuningValue(0)).toBe("0");
  expect(tuningValue(false)).toBe("false");
  expect(tuningValue(null)).toBe("Not configured");
  expect(tuningValue(["intake", "clarify"])).toBe("intake, clarify");
});
