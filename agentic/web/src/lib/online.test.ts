import { describe, expect, it } from "vitest";
import { metricStatus, rateLabel } from "./online";

describe("online metric rates against the release thresholds", () => {
  it("distinguishes an empty measurement from a measured failure", () => {
    expect(metricStatus({ passed: 0, total: 0, rate: null, threshold: 1 })).toBe("unavailable");
    expect(metricStatus({ passed: 0, total: 2, rate: 0, threshold: 1 })).toBe("below");
  });

  it("uses the full rate and an inclusive threshold", () => {
    expect(rateLabel(1999 / 2000)).toBe("99.95%");
    expect(rateLabel(null)).toBe("—");
    expect(metricStatus({ passed: 1999, total: 2000, rate: 1999 / 2000, threshold: 1 })).toBe("below");
    expect(metricStatus({ passed: 19, total: 20, rate: 19 / 20, threshold: 0.95 })).toBe("met");
  });

  it("reports budget compliance for each class relative to its own limit", () => {
    expect(metricStatus({ passed: 1, total: 2, rate: 0.5, threshold: null })).toBe("below");
    expect(metricStatus({ passed: 2, total: 2, rate: 1, threshold: null })).toBe("met");
  });
});
