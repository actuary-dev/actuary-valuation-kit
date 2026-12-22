import { describe, expect, it } from "vitest";
import { emptyDraft } from "@/store/studio";
import { prepareSteps } from "./steps";

describe("the numbered steps", () => {
  const draft = { ...emptyDraft(), settings: { Projection_Term: 20 }, parameters: { Term: { a: 1, b: 2 } } };

  it("show where the changes are until a check has passed", () => {
    expect(prepareSteps(false, emptyDraft(), false).workspace).toEqual({ state: "open" });
    const steps = prepareSteps(true, draft, false);
    expect(steps.workspace).toEqual({ state: "done" });
    expect(steps.setup).toEqual({ state: "edited", changes: 1 });
    expect(steps.product).toEqual({ state: "edited", changes: 2 });
    expect(steps.policies).toEqual({ state: "open" });
  });

  it("are complete once a check of exactly this setup has passed", () => {
    expect(Object.values(prepareSteps(true, draft, true)).every((step) => step.state === "done")).toBe(true);
  });
});
