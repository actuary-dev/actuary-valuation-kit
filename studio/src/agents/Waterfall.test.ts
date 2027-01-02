import { expect, test } from "vitest";
import { waterfallAxisRange } from "./Waterfall";

test("pads the range of AoC running levels", () => {
  // In millions: 125 + 1.25 = 126.25; + 6.20 = 132.45; + 1.45 = 133.90; - 0.45 = 133.45.
  // The span is 133.90 - 125.00 = 8.90, so 10% padding adds 0.89 to each end.
  expect(waterfallAxisRange([125_000_000, 126_250_000, 132_450_000, 133_900_000, 133_450_000, 133_450_000]))
    .toEqual({ low: 124_110_000, high: 134_790_000 });
});

test("includes the stored closing level even when the movements do not reconcile", () => {
  expect(waterfallAxisRange([-80, -84, -82, -70])).toEqual({ low: -85.4, high: -68.6 });
});

test("leaves room around an unchanged zero balance", () => {
  expect(waterfallAxisRange([0, 0])).toEqual({ low: -0.1, high: 0.1 });
});
