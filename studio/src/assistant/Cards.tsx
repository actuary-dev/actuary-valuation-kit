import { ArrowUpRight } from "lucide-react";
import type { ReactNode } from "react";
import type { AnswerCard, Bar, Source } from "@/api/assistant";
import { useRuns } from "@/api/client";
import { LineChart } from "@/components/LineChart";
import { Effects, Waterfall } from "@/components/Movement";
import { cn, columnFormat, exact, fmtCell, fmtCompact, fmtMonth, fmtPct, fmtStep, NONE } from "@/lib/format";
import { columnLabel, variableHint } from "@/lib/labels";
import { show } from "@/store/assistant";
import { Report } from "./Report";
import { useStudio } from "@/store/studio";

const money = (value: number | null | undefined) => <span title={exact(value)}>{value === 0 ? "–" : fmtCompact(value)}</span>;
type Total = { label: string; value: number };
const end = (bar: Bar | number | null | undefined, label: string): Total | null => {
  const value = typeof bar === "number" ? bar : bar?.value;
  return typeof value === "number" ? { label: typeof bar === "object" && bar?.label ? bar.label : label, value } : null;
};

/** One finding with its figures, and the way to the run they come from. */
export function AnswerCardView({ card }: { card: AnswerCard }) {
  const runs = useRuns().data?.runs;
  const from = runs?.find((r) => r.id === card.sources?.[0]?.run_id)?.valuation_date;
  return (
    <figure className="overflow-hidden rounded-xl border border-border bg-surface shadow-[var(--shadow-1)]">
      <figcaption className="flex items-baseline gap-2 px-4 pt-3">
        <span className="min-w-0 flex-1 font-semibold">{card.title}</span>
        {card.unit && <span className="type-caption shrink-0 font-normal text-text-3">{card.unit}</span>}
      </figcaption>
      <div className="px-4 pt-1.5 pb-3">{body(card, from)}</div>
      {card.sources?.length > 0 && <Origin sources={card.sources} />}
    </figure>
  );
}

function body(card: AnswerCard, from?: string): ReactNode {
  switch (card.kind) {
    case "metric":
      return (
        <>
          <div className="type-figure text-[30px] leading-9">{money(card.data.value)}{card.unit === "%" && card.data.value !== null && "%"}</div>
          {card.data.note && <div className="type-small text-text-2">{card.data.note}</div>}
        </>
      );
    case "comparison":
      return <Comparison {...card.data} />;
    case "waterfall":
      return <Waterfall start={end(card.data.start, "Start")} end={end(card.data.end, "End")} bars={known(card.data.bars)} />;
    case "sensitivity":
      return <Effects bars={known(card.data.bars)} />;
    case "series":
      return (
        <>
          <LineChart x={card.data.x} from={from} height={210} series={card.data.lines.map((l) => ({ name: l.label, values: l.values }))} />
          <details className="type-small mt-1">
            <summary>Show the figures</summary>
            <Figures columns={[{ key: "0", label: from ? "Month" : "", format: "text" }, ...card.data.lines.map((l, i) => ({ key: String(i + 1), label: l.label, format: "number" }))]} rows={card.data.x.map((x, i) => [from ? fmtMonth(from, Number(x)) : x, ...card.data.lines.map((l) => l.values[i] ?? null)])} />
          </details>
        </>
      );
    case "table":
      return <Figures columns={card.data.columns} rows={card.data.rows} />;
    case "report":
      return <Report title={card.title} data={card.data} />;
    default:
      return <p className="type-small text-text-2">This version of the studio cannot draw this card. Open its source to see the figures.</p>;
  }
}

/** A bar without a value is left out; its row in the table beside it says that it is missing. */
const known = (bars: Bar[]) => bars.filter((b): b is Total => typeof b.value === "number");

type ComparisonData = Extract<AnswerCard, { kind: "comparison" }>["data"];

function Comparison({ rows, a_label, b_label }: ComparisonData) {
  return (
    <div className="scroll-thin -mx-4 overflow-x-auto">
      <table className="grid-table w-full">
        <thead>
          <tr>
            <th className="!bg-transparent"><span className="sr-only">Figure</span></th>
            <th className="num whitespace-normal !bg-transparent align-bottom">{a_label}</th>
            <th className="num whitespace-normal !bg-transparent align-bottom">{b_label}</th>
            <th className="num !bg-transparent align-bottom">Change</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label}>
              <th scope="row" className="min-w-[6.5rem] !font-medium whitespace-normal">{r.label}</th>
              <td className="num">{money(r.a)}</td>
              <td className="num">{money(r.b)}</td>
              <td className="num font-medium">
                {money(r.change)}
                {!!r.change_pct && <span className="type-caption block font-normal text-text-2">{fmtPct(r.change_pct, 1)}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type TableData = Extract<AnswerCard, { kind: "table" }>["data"];
const SHOWN = 12;

function Figures({ columns, rows }: TableData) {
  const at = (row: TableData["rows"][number], key: string, i: number) => (Array.isArray(row) ? row[i] : row[key]);
  const numeric = columns.map((c, i) => !/text|date|id|code/i.test(c.format ?? "") && rows.some((r) => typeof at(r, c.key, i) === "number"));
  const formats = columns.map((c, i) => columnFormat(rows.map((r) => at(r, c.key, i))));
  const say = (value: unknown, i: number) => {
    if (value === null || value === undefined || value === "") return <span className="text-text-3">{NONE}</span>;
    if (!numeric[i] || typeof value !== "number") return String(value);
    return <span title={exact(value)}>{/percent|pct|%/i.test(columns[i].format ?? "") ? fmtPct(value, 1) : fmtCell(value, formats[i])}</span>;
  };
  const table = (part: TableData["rows"], head: boolean) => (
    <table className="grid-table w-full">
      <thead className={head ? "" : "sr-only"}>
        <tr>{columns.map((c, i) => <th key={c.key} className={cn("whitespace-normal !bg-transparent align-bottom", numeric[i] && "num")}>{c.label}</th>)}</tr>
      </thead>
      <tbody>
        {part.map((r, j) => <tr key={j}>{columns.map((c, i) => <td key={c.key} className={numeric[i] ? "num" : "whitespace-normal"}>{say(at(r, c.key, i), i)}</td>)}</tr>)}
      </tbody>
    </table>
  );
  if (!rows.length) return <p className="type-small text-text-2">No rows.</p>;
  return (
    <div className="-mx-4">
      <div className="scroll-thin overflow-x-auto">{table(rows.slice(0, SHOWN), true)}</div>
      {rows.length > SHOWN && (
        <details className="type-small px-4 pt-1">
          <summary>{rows.length - SHOWN} more rows</summary>
          <div className="scroll-thin -mx-4 max-h-96 overflow-auto">{table(rows.slice(SHOWN), false)}</div>
        </details>
      )}
    </div>
  );
}

/** Where the figures come from: one run opens in Results, two open side by side. */
function Origin({ sources }: { sources: Source[] }) {
  const runs = useRuns().data?.runs ?? [];
  const ids = [...new Set(sources.map((s) => s.run_id))];
  const name = (id: string) => runs.find((r) => r.id === id)?.label ?? "a run";
  const first = sources[0];
  const dated = runs.find((r) => r.id === first.run_id)?.valuation_date;
  const what = ids.length > 1 ? `${name(ids[0])} and ${name(ids[1])}` : [name(ids[0]), first.column && columnLabel(first.column), dated && typeof first.step === "number" && fmtStep(dated, first.step)].filter(Boolean).join(" · ");
  return (
    <button
      className="type-caption flex w-full items-center gap-1.5 border-t border-border bg-surface-2/50 px-4 py-2 text-left font-normal text-text-2 hover:bg-accent-soft hover:text-accent-text"
      title={[first.table, first.column && variableHint(first.column), first.case].filter(Boolean).join("\n")}
      onClick={() => {
        if (ids.length > 1) return show("compare", ids[0], ids[1]);
        useStudio.getState().setOpenTable(first.table ?? null);
        show("results", ids[0], null);
      }}
    >
      <span className="min-w-0 flex-1 truncate">From {what}</span>
      <span className="font-medium">{ids.length > 1 ? "Compare" : "Open"}</span>
      <ArrowUpRight size={13} aria-hidden="true" />
    </button>
  );
}
