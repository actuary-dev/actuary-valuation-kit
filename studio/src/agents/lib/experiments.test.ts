import { describe, expect, it } from "vitest";
import { change, comparisonText } from "./experiments";

describe("experiment comparison", () => {
  it("keeps unavailable observations and thresholds distinct", () => {
    expect(comparisonText(null, "rate")).toBe("—");
    expect(comparisonText(0, "rate")).toBe("0%");
    expect(comparisonText(0.95, "rate")).toBe("95%");
    expect(comparisonText(2.5, "seconds")).toBe("2.5 s");
  });

  it("shows both values only when an observation changed", () => {
    expect(change("pass", "pass")).toBe("pass");
    expect(change("pass", null)).toBe("pass → —");
    expect(change(null, "blocked")).toBe("— → blocked");
  });
});
