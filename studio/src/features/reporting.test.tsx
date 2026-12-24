import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { OutputFile, RunDetail } from "@/api/types";
import { projection } from "@/lib/reporting";
import { Ifrs17Card } from "./Results";
import { Comparability, Movers, Overlay } from "./Compare";

const data = vi.hoisted(() => ({
  totals: {
    csm_release: { value: -9500, missing: 0 }, csm_closing: { value: null, missing: 1 },
  } as Record<string, { value: number | null; missing: number; currencies?: string[] }>,
  stepsB: [3, 1, 2],
  pathsB: ["01", "1"],
  series: vi.fn((id: string, _path: string, _columns: string[], _scenario?: string) => ({
    data: id === "a"
      ? { Projection_Step: [2, 1, 4], amount: [10, 0, 100] }
      : { Projection_Step: data.stepsB, amount: [4, 20, null] },
  })),
}));
vi.mock("@/api/client", () => ({
  useOutput: (id: string, file: string) => ({
    data: file === "IFRS17_rollforward.csv"
      ? {
          columns: ["portfolio", "csm_release", "csm_closing"],
          rows: [["01", -1, 0]], total: 501, offset: 0,
          totals: data.totals,
        }
      : {
          columns: ["Scenario", "Projection_Step", "amount"], all_columns: ["Scenario", "Projection_Step", "amount"],
          dtypes: { Scenario: "text", Projection_Step: "int", amount: "float" },
          scenarios: id === "a" ? ["01", "1"] : data.pathsB,
        },
  }),
  useSeries: data.series,
  usePair: () => ({ data: {
    review: 2,
    checks: [
      { aspect: "Valuation date", status: "differs", effect: "info", a: "2025-12-31", b: "2026-03-31", detail: "A period-on-period comparison" },
      { aspect: "AVK version", status: "same", effect: "", a: "0.9.0", b: "0.9.0", detail: "" },
      { aspect: "Input contents", status: "differs", effect: "review", a: "12 files", b: "12 files", detail: "11 identical; changed: lapse.csv." },
      { aspect: "Currency", status: "unknown", effect: "review", a: null, b: null, detail: "Run records do not hold the currency." },
    ],
  }}),
  useMovers: () => ({ data: {
    scenario: null, scenarios: [], matched: 20001, only_a: 1, only_b: 1,
    missing_a: 0, missing_b: 0, paths_only_a: 0, paths_only_b: 0, additive: true,
    total_a: 20031, total_b: 20151, bridge: { matched: 100, entered: 50, exited: -30 },
    rows: [{ id: "00001", a: 11, b: 21, diff: 10, status: "matched" }],
  }}),
}));
vi.mock("@/components/LineChart", () => ({
  LineChart: ({ x, series }: { x: number[]; series: { values: (number | null)[] }[] }) =>
    <pre>{JSON.stringify([x, ...series.map((s) => s.values)])}</pre>,
}));

function renderOverlay() {
  const run = (id: string) => ({
    run: { id }, files: [{ kind: "aggregate", path: "TERM_aggregate_output.csv" }],
  }) as RunDetail;
  return renderToStaticMarkup(<Overlay a={run("a")} b={run("b")} />);
}

describe("review screens", () => {
  it("leaves a visible gap even when neither run supplies a step", () => {
    const file = { Projection_Step: [1, 3], amount: [10, 20] };
    expect(projection(file, ["amount"], file)?.series[0]).toEqual([10, null, 20]);
  });

  it("shows full population contributions independently of the ranked preview", () => {
    const run = (id: string) => ({
      run: { id }, files: [{ kind: "seriatim", path: "TERM_seriatim_output.csv" }],
    }) as RunDetail;
    const html = renderToStaticMarkup(<Movers a={run("a")} b={run("b")} />);
    for (const amount of ["20,031", "20,151", "+100", "+50", "(30)", "+120", "00001"]) {
      expect(html).toContain(amount);
    }
  });

  it("lists run-pair differences, counts those to review and folds the agreements", () => {
    const html = renderToStaticMarkup(<Comparability a="a" b="b" />);
    expect(html).toContain("2 differences to accept");
    expect(html).toContain("changed: lapse.csv");
    expect(html).toContain("Currency");
    expect(html).toMatch(/\d+ the same</);
    expect(html).not.toContain("AVK version");
    expect(html.match(/>review</g)?.length).toBe(2);
  });

  it("shows the book count, complete signed total and missing value on a small page", () => {
    const file = { kind: "rollforward", path: "IFRS17_rollforward.csv" } as OutputFile;
    const html = renderToStaticMarkup(<Ifrs17Card run="term" file={file} />);
    expect(html).toContain("501");
    expect(html).toContain("(9,500");
    expect(html).toContain("1 missing");
    expect(html).toContain(">–<");
  });

  it("names the currencies of a total that cannot be added", () => {
    const { totals } = data;
    data.totals = { csm_release: { value: null, missing: 0, currencies: ["GBP", "USD"] }, csm_closing: { value: null, missing: 0, currencies: ["GBP", "USD"] } };
    const file = { kind: "rollforward", path: "IFRS17_rollforward.csv" } as OutputFile;
    const html = renderToStaticMarkup(<Ifrs17Card run="term" file={file} />);
    data.totals = totals;
    expect(html).toContain("In GBP and USD, so not added");
    expect(html.match(/No total/g)).toHaveLength(2);
  });

  it("aligns the selected path by step, preserving unmatched and missing values", () => {
    const html = renderOverlay();
    expect(html).toContain("[[1,2,3,4],[0,10,null,100],[20,null,4,null],[20,null,null,null]]");
    expect(data.series.mock.calls.slice(-2).map((args) => args[3])).toEqual(["01", "01"]);
  });

  it("refuses to chart repeated steps and disjoint scenario sets", () => {
    data.stepsB = [1, 1, 2];
    expect(renderOverlay()).not.toContain("<pre>");
    data.stepsB = [3, 1, 2];
    data.pathsB = ["2"];
    expect(renderOverlay()).not.toContain("<pre>");
    data.pathsB = ["01", "1"];
  });
});
