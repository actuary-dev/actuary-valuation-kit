import * as RadixDialog from "@radix-ui/react-dialog";
import { Check, Image as Picture, Maximize2, Table2, X } from "lucide-react";
import { forwardRef, useEffect, useRef, useState, type ReactNode } from "react";
import { useRun, useSeries } from "@/api/client";
import type { Headline, RunDetail, RunMeta } from "@/api/types";
import { axisLabels, ticks } from "@/components/LineChart";
import type { MovementBar } from "@/components/Movement";
import { Button, useFocusBack } from "@/components/ui";
import { cn, fmtCell, fmtCompact, fmtDate, fmtMonth, fmtPct, fmtStep, keys } from "@/lib/format";
import { caseLabel, columnLabel } from "@/lib/labels";
import { projection } from "@/lib/reporting";

export type SlideChart =
  | { kind: "bars"; title: string; bars: MovementBar[]; signed?: boolean }
  | { kind: "steps"; title: string; start: number; end: number; bars: MovementBar[] }
  | { kind: "line"; title: string; from: string; x: number[]; y: (number | null)[] };

/** One answer for a meeting: a figure, what it is, what moved, one chart, and its table. */
export interface SlideData {
  title: string;
  figure: number | null;
  note: string;
  change?: string;
  chart?: SlideChart;
  table: (string | number | null)[][];
}

// The colours of the light theme: a slide is white, whatever the theme of the screen.
const INK = "#1c1b18", SOFT = "#55514a", LINE = "#e3ded3", UP = "#0f766e", DOWN = "#9a3412";
const SANS = '"Inter Variable", "Segoe UI", Arial, sans-serif', DISPLAY = '"Fraunces Variable", Georgia, serif';
const MOST = 7; // rows of bars that stay readable from the back of a room
const LEFT = 90, RIGHT = 1510, TOP = 535, BOTTOM = 840;

function Text({ x, y, size, children, fill = INK, weight = 400, end, font = SANS, room }: { x: number; y: number; size: number; children: string; fill?: string; weight?: number; end?: boolean; font?: string; room?: number }) {
  const most = room ? Math.floor(room / (size * 0.53)) : Infinity;
  return <text x={x} y={y} fontSize={size} fill={fill} fontWeight={weight} fontFamily={font} textAnchor={end ? "end" : "start"}>{children.length > most ? `${children.slice(0, most - 1).trimEnd()}…` : children}</text>;
}

function Rows({ chart }: { chart: Exclude<SlideChart, { kind: "line" }> }) {
  const steps = chart.kind === "steps";
  const shown = chart.bars.slice(0, MOST);
  let at = 0;
  const bars = shown.map((b) => ({ ...b, from: steps ? at : 0, to: steps ? (at += b.value) : b.value }));
  const low = Math.min(0, ...bars.map((b) => b.to)), high = Math.max(0, ...bars.map((b) => b.to));
  const [begin, finish] = [650, 1290];
  const x = (value: number) => begin + ((value - low) / (high - low || 1)) * (finish - begin);
  const height = Math.min(110, (BOTTOM - TOP) / (bars.length + (steps ? 2 : 0)));
  const size = Math.min(34, height * 0.62);
  const line = (i: number) => TOP + height * i + height / 2;
  const total = (label: string, value: number, i: number) => <g key={label}><Text x={LEFT} y={line(i) + size * 0.35} size={size} weight={600}>{label}</Text><Text x={RIGHT} y={line(i) + size * 0.35} size={size} weight={600} end>{fmtCompact(value)}</Text></g>;
  return <>
    {chart.kind === "steps" && total("Opening", chart.start, 0)}
    {bars.map((b, row) => {
      const i = row + (steps ? 1 : 0);
      return <g key={row}>
        <Text x={LEFT} y={line(i) + size * 0.35} size={size} fill={SOFT} room={begin - LEFT - 20}>{b.label}</Text>
        <rect x={Math.min(x(b.from), x(b.to))} y={line(i) - height * 0.32} width={Math.max(3, Math.abs(x(b.to) - x(b.from)))} height={height * 0.64} rx={5} fill={b.value < 0 ? DOWN : UP} />
        <Text x={RIGHT} y={line(i) + size * 0.35} size={size} weight={600} end>{(steps || (chart.kind === "bars" && chart.signed)) && b.value > 0 ? `+${fmtCompact(b.value)}` : fmtCompact(b.value)}</Text>
      </g>;
    })}
    {!steps && low < 0 && high > 0 && <line x1={x(0)} x2={x(0)} y1={TOP} y2={TOP + height * bars.length} stroke={SOFT} strokeWidth={2} />}
    {chart.kind === "steps" && total("Closing", chart.end, bars.length + 1)}
  </>;
}

function Line({ chart }: { chart: Extract<SlideChart, { kind: "line" }> }) {
  const known = chart.y.filter((v): v is number => v !== null);
  const low = Math.min(0, ...known), high = Math.max(0, ...known);
  const marks = ticks(low, high, 4);
  const labels = axisLabels(marks);
  const [first, last] = [chart.x[0], chart.x.at(-1)!];
  const x = (v: number) => LEFT + 130 + ((v - first) / (last - first || 1)) * (RIGHT - LEFT - 130);
  const y = (v: number) => BOTTOM - 35 - ((v - low) / (high - low || 1)) * (BOTTOM - 35 - TOP);
  let pen = "M";
  const path = chart.x.map((step, i) => {
    const v = chart.y[i];
    if (v === null) { pen = "M"; return ""; }
    const move = `${pen}${x(step).toFixed(1)} ${y(v).toFixed(1)}`;
    pen = "L";
    return move;
  }).join("");
  return <>
    {marks.map((v, i) => <g key={v}><line x1={LEFT + 130} x2={RIGHT} y1={y(v)} y2={y(v)} stroke={v === 0 ? SOFT : LINE} strokeWidth={2} /><Text x={LEFT + 112} y={y(v) + 8} size={23} fill={SOFT} end>{labels[i]}</Text></g>)}
    <path d={path} fill="none" stroke={UP} strokeWidth={6} strokeLinejoin="round" />
    <Text x={LEFT + 130} y={BOTTOM + 12} size={23} fill={SOFT}>{fmtStep(chart.from, first)}</Text>
    <Text x={RIGHT} y={BOTTOM + 12} size={23} fill={SOFT} end>{fmtMonth(chart.from, last)}</Text>
  </>;
}

/** The answer as one drawing, so that the screen and the copied picture are the same. */
export const Slide = forwardRef<SVGSVGElement, { data: SlideData; className?: string }>(function Slide({ data, className }, ref) {
  const figure = data.figure === null ? "Not available" : fmtCompact(data.figure);
  return (
    <svg ref={ref} xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width={1600} height={900} className={className} role="img" aria-label={[data.title, figure, data.change, data.note].filter(Boolean).join(". ")}>
      <rect width={1600} height={900} fill="#ffffff" />
      <Text x={LEFT} y={112} size={44} weight={600} fill={SOFT} room={RIGHT - LEFT}>{data.title}</Text>
      <Text x={LEFT - 6} y={272} size={168} weight={600} font={DISPLAY}>{figure}</Text>
      {data.change && <Text x={LEFT} y={346} size={42} weight={600} room={RIGHT - LEFT}>{data.change}</Text>}
      <Text x={LEFT} y={data.change ? 400 : 346} size={30} fill={SOFT} room={RIGHT - LEFT}>{data.note}</Text>
      {data.chart && <>
        <Text x={LEFT} y={492} size={30} weight={600} room={RIGHT - LEFT}>{data.chart.kind !== "line" && data.chart.bars.length > MOST ? `${data.chart.title}: the ${MOST} largest of ${data.chart.bars.length}` : data.chart.title}</Text>
        {data.chart.kind === "line" ? <Line chart={data.chart} /> : <Rows chart={data.chart} />}
      </>}
    </svg>
  );
});

let fonts: Promise<string> | undefined;
/** The page's own fonts, written into the drawing: a picture cannot load them. */
function embedded(): Promise<string> {
  const faces = [...document.styleSheets].flatMap((sheet) => [...sheet.cssRules].flatMap((rule) => {
    if (!(rule instanceof CSSFontFaceRule)) return [];
    const family = rule.style.getPropertyValue("font-family").replace(/["']/g, "");
    const url = /url\(["']?([^"')]+)/.exec(rule.style.getPropertyValue("src"))?.[1];
    return url && /^(Inter|Fraunces) /.test(family) ? [{ family, url: new URL(url, sheet.href ?? location.href).href }] : [];
  }));
  return Promise.all(faces.map(async ({ family, url }) => {
    const bytes = new Uint8Array(await (await fetch(url)).arrayBuffer());
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return `@font-face{font-family:"${family}";font-weight:100 900;src:url(data:font/woff2;base64,${btoa(binary)})}`;
  })).then((rules) => rules.join(""));
}

async function picture(svg: SVGSVGElement): Promise<Blob> {
  const copy = svg.cloneNode(true) as SVGSVGElement;
  copy.removeAttribute("class");
  const style = document.createElementNS("http://www.w3.org/2000/svg", "style");
  style.textContent = await (fonts ??= embedded()).catch(() => ((fonts = undefined), ""));
  copy.prepend(style);
  const image = new Image();
  image.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(copy));
  await image.decode();
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [2400, 1350];
  canvas.getContext("2d")!.drawImage(image, 0, 0, 2400, 1350);
  return new Promise((done, fail) => canvas.toBlob((blob) => (blob ? done(blob) : fail(new Error("The picture could not be made."))), "image/png"));
}

/** Tab-separated for Excel and a real table for a slide or a document. Figures stay numbers. */
export function tableText(table: SlideData["table"]): { plain: string; html: string } {
  const safe = (v: string | number | null) => String(v ?? "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]!);
  const cell = (v: string | number | null, tag: string) => `<${tag}${typeof v === "number" ? ' align="right"' : ""}>${safe(v)}</${tag}>`;
  return {
    plain: table.map((row) => row.map((v) => String(v ?? "").replace(/[\t\n]/g, " ")).join("\t")).join("\n"),
    html: `<table>${table.map((row, i) => `<tr>${row.map((v) => cell(v, i ? "td" : "th")).join("")}</tr>`).join("")}</table>`,
  };
}

/** Full screen, and the answer as a picture or a table for a slide or Excel. */
export function Present({ data }: { data: SlideData }) {
  const [open, setOpen] = useState(false);
  const focus = useFocusBack();
  const [quiet, setQuiet] = useState(false);
  const [said, say] = useState<{ what: "picture" | "table"; text: string } | null>(null);
  const drawing = useRef<SVGSVGElement>(null);
  useEffect(() => {
    if (!said) return;
    const later = setTimeout(() => say(null), 4000);
    return () => clearTimeout(later);
  }, [said]);
  // The buttons leave the screen when nothing moves, so that only the answer is left.
  useEffect(() => {
    if (!open) return;
    let timer = 0;
    const wake = () => { setQuiet(false); clearTimeout(timer); timer = window.setTimeout(() => setQuiet(true), 2500); };
    const left = () => { if (!document.fullscreenElement) setOpen(false); };
    wake();
    void document.documentElement.requestFullscreen?.().catch(() => undefined);
    addEventListener("pointermove", wake);
    addEventListener("keydown", wake);
    document.addEventListener("fullscreenchange", left);
    return () => {
      clearTimeout(timer);
      removeEventListener("pointermove", wake);
      removeEventListener("keydown", wake);
      document.removeEventListener("fullscreenchange", left);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
  }, [open]);
  const copy = async (what: "picture" | "table") => {
    const parts = (): Record<string, Blob | Promise<Blob>> => {
      if (what === "picture") return { "image/png": picture(drawing.current!) };
      const { plain, html } = tableText(data.table);
      return { "text/plain": new Blob([plain], { type: "text/plain" }), "text/html": new Blob([html], { type: "text/html" }) };
    };
    try {
      await navigator.clipboard.write([new ClipboardItem(parts())]);
      say({ what, text: `Copied. Paste it with ${keys("V")}` });
    } catch {
      say({ what, text: "The browser did not allow copying. Click the page and try again" });
    }
  };
  const buttons = (size: "sm" | "md"): ReactNode => (["picture", "table"] as const).map((what) => (
    <Button key={what} size={size} icon={said?.what === what && said.text.startsWith("Copied") ? <Check size={14} /> : what === "picture" ? <Picture size={14} /> : <Table2 size={14} />}
      title={what === "picture" ? "The answer and its chart, for a slide or an e-mail" : "The figures, for a slide or Excel"} onClick={() => void copy(what)}>Copy {what}</Button>
  ));
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" icon={<Maximize2 size={14} />} onClick={() => setOpen(true)}>Full screen</Button>
      {buttons("sm")}
      <span role="status" className="type-small text-text-2">{!open && said?.text}</span>
      <div hidden><Slide ref={drawing} data={data} /></div>
      <RadixDialog.Root open={open} onOpenChange={setOpen}>
        <RadixDialog.Portal>
          <RadixDialog.Content {...focus} aria-describedby={undefined} className={cn("fixed inset-0 z-50 flex items-center justify-center bg-white outline-none", quiet && "cursor-none")}>
            <RadixDialog.Title className="sr-only">{data.title}</RadixDialog.Title>
            <Slide data={data} className="h-full w-full" />
            <div className={cn("absolute top-4 right-4 flex items-center gap-2 transition-opacity focus-within:has-focus-visible:opacity-100", quiet && "opacity-0")}>
              <span role="status" className="rounded-md bg-surface px-2 text-[13px] text-text empty:hidden">{said?.text}</span>
              {buttons("sm")}
              <RadixDialog.Close asChild><Button size="sm" icon={<X size={14} />}>Close</Button></RadixDialog.Close>
            </div>
          </RadixDialog.Content>
        </RadixDialog.Portal>
      </RadixDialog.Root>
    </div>
  );
}

/** The figure of one product, with the chart that says most about it: what the stresses or the cases
 * do, else the change since the run before, else how the figure runs off. */
export function PresentAnswer({ detail, base, items, measure, note, before }: { detail: RunDetail; base: Headline; items: Headline[]; measure: string; note: string; before?: RunMeta }) {
  const run = detail.run;
  const unit = run.currency;
  const now = base.values[measure];
  const stresses = Object.entries(base.values).filter(([name]) => name.startsWith("CAPITAL_"));
  const cases = items.filter((h) => h !== base);
  const alone = !stresses.length && !cases.length;
  const other = useRun(alone && before ? before.id : null);
  const was = other.data?.headline.find((h) => h.product === base.product && h.case === base.case && h.statistic === base.statistic && h.measure === base.measure && h.step === base.step && other.data!.run.currency === unit);
  const then = was?.values[measure];
  const plain = alone && (!before || (other.data && typeof then !== "number")) && base.scenarios <= 1;
  const series = useSeries(run.id, plain ? base.file : null, plain ? ["Projection_Step", measure] : []);
  const line = series.data && projection(series.data, [measure]);
  const from = line ? line.x.findIndex((x) => x >= base.step) : -1;
  const day = (r: RunMeta, one: RunMeta) => (r.valuation_date === one.valuation_date ? r.label : fmtDate(r.valuation_date, "long"));

  const names = [measure, ...Object.keys(base.values).filter((name) => name !== measure)];
  const figures = names.map((name) => [columnLabel(name), base.values[name], ...cases.map((c) => c.values[name] ?? null), ...(was ? [was.values[name] ?? null] : [])]);
  const table = [["", ...(was && before ? [day(run, before)] : [cases.length ? caseLabel(base.case) : fmtStep(run.valuation_date, base.step, "long")]), ...cases.map((c) => caseLabel(c.case)), ...(was && before ? [day(before, run)] : [])], ...figures];
  if (unit) table[0][0] = `Amounts in ${unit}`;

  let change: string | undefined;
  let chart: SlideChart | undefined;
  const moved = (by: number, base: number) => by === 0 ? "No change" : `${fmtCompact(Math.abs(by))} ${by > 0 ? "higher" : "lower"}${base ? ` (${fmtPct((Math.abs(by) / Math.abs(base)) * 100, 1).replace("+", "")})` : ""}`;
  if (stresses.length) chart = { kind: "bars", title: "What each stress asks for by itself", bars: stresses.flatMap(([name, value]) => (value ? [{ label: columnLabel(name).replace(/^Capital for the (.)/, (_, first: string) => first.toUpperCase()), value }] : [])).sort((a, b) => b.value - a.value) };
  else if (cases.length && typeof now === "number") {
    const bars = cases.flatMap((c) => { const v = c.values[measure]; return typeof v === "number" ? [{ label: caseLabel(c.case), value: v - now }] : []; }).sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
    if (bars.length === 1) {
      change = `${bars[0].label}: ${moved(bars[0].value, now).replace(/^No/, "no")}`;
      chart = { kind: "bars", title: "Without and with the change", bars: [{ label: caseLabel(base.case), value: now }, { label: bars[0].label, value: now + bars[0].value }] };
    } else if (bars.length) chart = { kind: "bars", title: "What each case changes", bars, signed: true };
  } else if (before && typeof then === "number" && typeof now === "number") {
    change = `${moved(now - then, then)}${now === then ? "" : " than"} ${now === then ? "since " : ""}${before.valuation_date === run.valuation_date ? `“${before.label}”` : `on ${fmtDate(before.valuation_date, "long")}`}`;
    chart = { kind: "bars", title: before.valuation_date === run.valuation_date ? "Before and after" : "The two dates", bars: [{ label: day(before, run), value: then }, { label: day(run, before), value: now }] };
  } else if (line && from >= 0 && line.x.length > from + 1) chart = { kind: "line", title: "How it runs off", from: run.valuation_date, x: line.x.slice(from), y: line.series[0].slice(from) };
  return <Present data={{ title: columnLabel(measure), figure: now, note: [now !== null && Math.abs(now) >= 1e4 && fmtCell(now), note].filter(Boolean).join(" · "), change, chart, table }} />;
}
