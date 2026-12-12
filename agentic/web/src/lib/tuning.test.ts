import { describe, expect, it } from "vitest";
import { createDemoStore } from "@/mocks/backend";
import recording from "@/mocks/fixtures/tuning.json";
import { filterTuning, tuningValue } from "./tuning";

describe("tuning inventory", () => {
  it("serves the recorded inventory through the demo transport", async () => {
    const api = createDemoStore().client({ user: "demo-actuary", role: "requester" });
    expect(await api.tuning()).toEqual(recording);
  });

  it("searches across the source, setting and group with case-insensitive terms", () => {
    const groups = filterTuning(recording.groups, "  PROMPTS critic.MD ");
    expect(groups.map((group) => group.name)).toEqual(["Prompts"]);
    expect(groups[0].items.map((item) => item.name)).toEqual(["critic.md"]);
    expect(filterTuning(recording.groups, "evals/thresholds.yaml")).toHaveLength(1);
    expect(filterTuning(recording.groups, "no such setting")).toEqual([]);
    expect(filterTuning(recording.groups, " ")).toEqual(recording.groups);
  });

  it("keeps zero, false and the order of settings with multiple values", () => {
    expect(tuningValue(0)).toBe("0");
    expect(tuningValue(false)).toBe("false");
    expect(tuningValue(null)).toBe("Not configured");
    expect(tuningValue(["intake", "clarify"])).toBe("intake, clarify");
  });
});
