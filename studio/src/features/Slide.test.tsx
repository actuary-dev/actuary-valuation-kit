import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Slide, tableText, type SlideData } from "./Slide";

const data: SlideData = {
  title: "Best estimate liability", figure: 1583520, note: "USD · 305 Term policies", change: "109.3k lower (6.5%) than on 31 December 2025",
  chart: { kind: "bars", title: "What each case changes", signed: true, bars: [{ label: "Deaths & lapses 10% higher", value: -90000 }, { label: "Interest", value: 45000 }] },
  table: [["Amounts in USD", "31 January 2026"], ["Reserves <best estimate>", -1234.5], ["Missing", null]],
};

describe("an answer for a meeting", () => {
  it("draws the figure, what moved and one bar for each case", () => {
    const html = renderToStaticMarkup(<Slide data={data} />);
    for (const text of ["1.58m", "109.3k lower (6.5%)", "What each case changes", "(90.0k)", "+45.0k"]) expect(html).toContain(text);
    expect(html.match(/<rect/g)).toHaveLength(3); // the page and two bars
  });

  it("draws a line that breaks where a month is missing", () => {
    const html = renderToStaticMarkup(<Slide data={{ ...data, chart: { kind: "line", title: "How it runs off", from: "2025-12-31", x: [1, 2, 3, 4, 5], y: [5, 4, null, 2, 1] } }} />);
    expect(/ d="([^"]+)"/.exec(html)![1].match(/M/g)).toHaveLength(2);
    expect(html).toContain("31 Dec 2025");
  });

  it("copies figures as numbers, for Excel and for a slide", () => {
    const { plain, html } = tableText(data.table);
    expect(plain).toBe("Amounts in USD\t31 January 2026\nReserves <best estimate>\t-1234.5\nMissing\t");
    expect(html).toContain("<th>Amounts in USD</th>");
    expect(html).toContain('<td>Reserves &lt;best estimate&gt;</td><td align="right">-1234.5</td>');
  });
});
