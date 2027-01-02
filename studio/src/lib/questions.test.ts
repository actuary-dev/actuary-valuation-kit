import { describe, expect, it } from "vitest";
import { together } from "./questions";

describe("moved sliders", () => {
  it("become one case, in plain words", () => {
    expect(together({ mortality: 0, lapse: 0 })).toBeNull();
    expect(together({ mortality: 10, lapse: 0, interest: -0.25 })).toEqual({
      label: "Deaths 10% higher and interest 0.25 percentage points lower",
      case: { Name: "Deaths 10 percent higher and interest 0.25 points lower", Shocks: { mortality: { Multiplicative: 1.1 }, interest: { Additive: -0.0025 } } },
    });
  });

  it("have a short name when there are many, because it is part of each file's name", () => {
    const all = together({ mortality: 50, lapse: -50, interest: 2, expense: -5 })!;
    expect(all.label).toBe("Deaths 50% higher, lapses 50% lower, interest 2 percentage points higher and expenses 5% lower");
    expect(all.case.Name).toBe("4 changes together");
  });
});
