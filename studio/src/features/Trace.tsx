import { ArrowLeft, Copy } from "lucide-react";
import { useState, type ReactNode } from "react";
import { create } from "zustand";
import { useOutput, useRun } from "@/api/client";
import { useTrace, useWeights, type Trace, type TraceTarget } from "@/api/traces";
import type { Headline } from "@/api/types";
import { Button, Dialog, Field, Input, Notice, Spinner } from "@/components/ui";
import { cn, fmtDate, fmtNumber, fmtStep, fmtTime } from "@/lib/format";
import { caseLabel, columnLabel, inCurrency, productLabel, prose, readable, tableLabel, variableHint } from "@/lib/labels";
import { navigate } from "@/shell/router";
import { useStudio } from "@/store/studio";

/** A figure on a result screen: one AVK can trace, the change between two of them, or a cell of
 * a table that AVK writes as a whole. */
export type Figure =
  | { is: "traced"; target: TraceTarget; paths?: number }
  | { is: "change"; label: string; from: Side; to: Side }
  | { is: "written"; run: string; label: string; measure: string; value: number | null; file: string; where: string; groups?: boolean; target?: TraceTarget };
interface Side { name: string; value: number; figure: Figure; target: TraceTarget }

/** A headline figure of a run. AVK traces every case it projects; the combined stresses are none. */
export function headlineFigure(run: string, h: Headline, measure: string): Figure {
  const target = { run, product: h.product, case: h.case, measure, step: h.step };
  return h.case !== "StressCapital" ? { is: "traced", target, paths: h.scenarios }
    : { is: "written", run, label: columnLabel(measure), measure, value: h.values[measure] ?? null, file: h.file, where: `${productLabel(h.product)} · ${caseLabel(h.case)}`, target };
}

/** What a figure is, where the run writes it without a formula that AVK can trace. */
const MEANING: [RegExp, string][] = [
  [/^TOTAL_CAPITAL$/, "The combined capital of the stresses plus the operational risk."],
  [/^DIVERSIFIED_CAPITAL$/, "The stresses combined with the correlations of the run."],
  [/^COMBINED_CAPITAL$/, "The diversified capital, or the floor of the run on the sum of the stresses where that is larger."],
  [/^OPERATIONAL_RISK$/, "The larger of a charge on premiums and a charge on the liability."],
  [/^COST_OF_CAPITAL$/, "The cost of holding the total capital for one month."],
  [/^PV_COST_OF_CAPITAL$/, "The present value of the future cost of holding the capital."],
  [/^CAPITAL_/, "What this stress asks for by itself, before the stresses are combined."],
  [/^(CSM|LOSS_COMPONENT|RI_CSM|LOSS_RECOVERY_COMPONENT)_CLOSING$/, "Opening plus new business, interest, experience, changed assumptions and release, each with the sign it has in the table."],
  [/_CHANGE_PCT$/, "The change from the Base case as a percentage of the Base figure."],
  [/_CHANGE$/, "The figure of this case less the figure of the Base case."],
];

const useReason = create<{ figure: Figure | null }>(() => ({ figure: null }));
export const explain = (figure: Figure) => useReason.setState({ figure });
export const closeReason = () => useReason.setState({ figure: null });
/** What pressing a figure does, or nothing where there is no reason to open. */
export const opens = (figure: Figure | null) => (figure ? () => explain(figure) : undefined);

/** Shows why a figure is what it is. Mounted once; every figure opens the same panel. */
export function ReasonHost() {
  const figure = useReason((s) => s.figure);
  if (!figure) return null;
  if (figure.is === "traced") return <TraceDialog key={JSON.stringify(figure)} first={figure.target} paths={figure.paths ?? 1} onClose={closeReason} />;
  return figure.is === "change" ? <ChangeDialog figure={figure} onClose={closeReason} /> : <WrittenDialog figure={figure} onClose={closeReason} />;
}

/** A figure in a line or a table that opens its reason. */
export function Reason({ figure, label, children, quiet }: { figure: Figure | null; label: string; children: ReactNode; quiet?: boolean }) {
  if (!figure) return children;
  return (
    <button type="button" aria-haspopup="dialog" aria-label={`Why: ${label}`} tabIndex={quiet ? -1 : undefined} onClick={() => explain(figure)}
      className="cursor-pointer rounded-sm text-inherit tabular-nums decoration-accent/60 decoration-dotted underline-offset-4 hover:underline focus-visible:underline">
      {children}
    </button>
  );
}

/** A large amount that opens where it comes from. */
export function TraceButton({ figure, measure, title, children }: { figure: Figure; measure: string; title?: string; children: ReactNode }) {
  return (
    <button
      type="button"
      title={title ?? variableHint(measure)}
      aria-haspopup="dialog"
      aria-label={`Why: ${columnLabel(measure)}`}
      onClick={() => explain(figure)}
      className="flex min-w-0 rounded-xl text-left *:w-full hover:bg-surface-2"
    >
      {children}
    </button>
  );
}

function TraceDialog({ first, paths, onClose }: { first: TraceTarget; paths: number; onClose: () => void }) {
  const [trail, setTrail] = useState([first]);
  const [path, setPath] = useState(first.path ?? "");
  const [typed, setTyped] = useState("");
  const run = useRun(first.run);
  const current = { ...trail[trail.length - 1], path };
  const needsPath = paths > 1 && !path;
  const trace = useTrace(needsPath ? null : current);
  const follow = (measure: string, step: number) => setTrail([...trail, { ...first, measure, step }]);
  const day = run.data ? fmtStep(run.data.run.valuation_date, current.step, "long") : `projection step ${current.step}`;
  return (
    <Dialog
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title={columnLabel(current.measure)}
      description={[productLabel(current.product), current.policy && `policy ${current.policy}`, current.case !== "Base" && caseLabel(current.case), day, path && `path ${path}`].filter(Boolean).join(" · ")}
    >
      <div className="flex flex-col gap-5">
        {trail.length > 1 && (
          <div>
            <Button size="sm" icon={<ArrowLeft size={14} />} onClick={() => setTrail(trail.slice(0, -1))}>
              Back to {columnLabel(trail[trail.length - 2].measure)}
            </Button>
          </div>
        )}
        {paths > 1 && (
          <form className="flex items-end gap-2" onSubmit={(event) => { event.preventDefault(); setPath(typed.trim()); }}>
            <Field label="Economic path" hint={`The figure summarises ${paths} paths. A trace follows one of them.`}>
              <Input value={typed} onChange={(event) => setTyped(event.target.value)} />
            </Field>
            <Button type="submit" disabled={!typed.trim()}>Trace this path</Button>
          </form>
        )}
        {trace.isLoading && <Spinner label="Reading the run" />}
        {trace.error && <Notice tone="warn">AVK cannot trace this figure. {trace.error.message}</Notice>}
        {trace.data && <Body trace={trace.data} target={current} follow={follow} />}
        <Origin run={first.run} onClose={onClose} />
      </div>
    </Dialog>
  );
}

function ChangeDialog({ figure: { label, from, to }, onClose }: { figure: Extract<Figure, { is: "change" }>; onClose: () => void }) {
  const run = useRun(to.target.run);
  const side = (s: Side): ReactNode => <Follow onClick={() => explain(s.figure)}>{s.name}</Follow>;
  return (
    <Dialog open wide onOpenChange={(open) => !open && onClose()} title={label} description={`${productLabel(to.target.product)} · ${columnLabel(to.target.measure)}`}>
      <div className="flex flex-col gap-5">
        <section aria-label="Amount">
          <div className="type-title tabular-nums">{amount(to.value - from.value)}</div>
          {run.data?.run.currency && <p className="type-small text-text-2">In {run.data.run.currency}</p>}
        </section>
        <Part title="Formula in words" note="One figure less the other. Press a figure to see its own formula and inputs.">
          <Rows heads={["Figure", "Amount"]} rows={[
            { key: "to", label: side(to), values: [amount(to.value)] },
            { key: "from", label: <>less {side(from)}</>, values: [amount(from.value)] },
            { key: "change", label: "Change", values: [amount(to.value - from.value)], strong: true },
          ]} />
        </Part>
        <Heaviest target={to.target} against={from.target} of={to.value - from.value} />
        {[...new Set([to.target.run, from.target.run])].map((id) => <Origin key={id} run={id} onClose={onClose} />)}
      </div>
    </Dialog>
  );
}

/** A figure of a table that the run writes whole, such as an IFRS 17 roll-forward. */
function WrittenDialog({ figure, onClose }: { figure: Extract<Figure, { is: "written" }>; onClose: () => void }) {
  const { run, label, measure, value, file, where, groups, target } = figure;
  const meaning = MEANING.find(([name]) => name.test(measure))?.[1];
  const table = useOutput(run, groups ? file : null, { limit: 10, sort: measure, desc: (value ?? 0) >= 0 });
  const at = table.data?.columns.indexOf(measure) ?? -1;
  const keys = ["Product", "portfolio", "cohort", "profitability"].filter((key) => table.data?.columns.includes(key));
  const cell = (row: unknown[], key: string) => { const found = String(row[table.data!.columns.indexOf(key)] ?? ""); return key === "Product" ? productLabel(found) : found; };
  return (
    <Dialog open wide onOpenChange={(open) => !open && onClose()} title={label} description={where}>
      <div className="flex flex-col gap-5">
        <section aria-label="Amount"><div className="type-title tabular-nums">{amount(value)}</div></section>
        {meaning && <Part title="Formula in words"><p>{meaning}</p></Part>}
        <Notice>AVK cannot trace this figure further: the run writes it to {file} without the formula columns and tables behind it.</Notice>
        {target && <Heaviest target={target} of={value} />}
        {table.isLoading && <Spinner label="Reading the contract groups" />}
        {at >= 0 && (table.data?.rows.length ?? 0) > 0 && (
          <Part title="Contract groups that weigh most" note={`${fmtNumber(table.data!.total)} groups in ${file}.`}>
            <Rows heads={["Group", "Amount"]} rows={table.data!.rows.map((row, i) => ({ key: String(i), label: [...new Set(keys.map((key) => cell(row, key)).filter((text) => text !== row[table.data!.columns.indexOf("Product")]))].join(" · "), values: [amount(row[at] as number | null)] }))} />
          </Part>
        )}
        <Button size="sm" className="self-start" onClick={() => { useStudio.getState().setOpenRun(run); useStudio.getState().setOpenTable(file); navigate("results"); onClose(); }}>Open the whole table</Button>
        <Origin run={run} onClose={onClose} />
      </div>
    </Dialog>
  );
}

/** The run a figure came from. */
function Origin({ run: id, onClose }: { run: string; onClose: () => void }) {
  const found = useRun(id);
  if (!found.data) return null;
  const { run, record } = found.data;
  const policies = run.policies ?? Object.values((record?.scope as { policies?: Record<string, number> } | undefined)?.policies ?? {}).reduce((sum, n) => sum + n, 0);
  const inputs = Object.keys((record?.inputs as object | undefined) ?? {}).length;
  const open = () => { useStudio.getState().setOpenRun(id); navigate("results"); onClose(); };
  return (
    <Part title="The run it came from">
      <dl className="type-small grid grid-cols-[8rem_minmax(0,1fr)] gap-y-1.5">
        <dt className="text-text-2">Run</dt><dd><Follow onClick={open}>{run.label}</Follow>, {fmtTime(run.created)}</dd>
        <dt className="text-text-2">Valued on</dt><dd>{fmtDate(run.valuation_date, "long")}{policies ? `, ${fmtNumber(policies)} policies` : ""}</dd>
        <dt className="text-text-2">Run file</dt><dd className="break-words">{run.run_file}{found.data.changes.length > 0 && `, with ${found.data.changes.length} ${found.data.changes.length === 1 ? "change" : "changes"}`}</dd>
        {inputs > 0 && <><dt className="text-text-2">Files read</dt><dd>{inputs}, each with its fingerprint under Changes and provenance</dd></>}
      </dl>
    </Part>
  );
}

/** The policies with the largest part of a figure or a change, calculated from the run's inputs. */
function Heaviest({ target, against, of }: { target: TraceTarget; against?: TraceTarget; of: number | null }) {
  const found = useWeights(target, against);
  const { rows = [], total = null, other = null, policies = 0, reason } = found.data ?? {};
  return (
    <Part title="Policies that weigh most" note={rows.some((row) => row.value) ? `The largest of ${fmtNumber(policies)} policies, on the same date as the figure.` : undefined}>
      {found.isLoading ? <Spinner label="Calculating what each policy adds" /> : rows.length > 0 && rows.every((row) => row.value === 0) ? <p className="type-small text-text-2">{against ? "No policy changed." : "Every policy adds zero."}</p> : found.error || reason ? <Notice tone={found.error ? "warn" : undefined}>{reason ?? found.error?.message}</Notice> : (
        <Rows heads={["Policy", "Amount"]} rows={[
          ...rows.map((row): Row => ({ key: row.id, label: row.id, values: [amount(row.value)] })),
          ...(total === null ? [] : [
            { key: " other", label: `Other policies (${fmtNumber(policies - rows.length)})`, values: [amount(residual(other, total))] },
            { key: " total", label: "All policies", values: [amount(total)], strong: true },
            ...(of !== null && residual(of - total, of) !== 0 ? [{ key: " gap", label: "Unresolved", values: [amount(of - total)] }] : []),
          ]),
        ]} />
      )}
    </Part>
  );
}

function Body({ trace, target, follow }: { trace: Trace; target: TraceTarget; follow: (measure: string, step: number) => void }) {
  const units = inCurrency(String(trace.dictionary.units ?? ""), trace.currency);
  const own = (trace.evidence?.rows[0]?.[trace.measure] ?? null) as number | null;
  const additive = trace.dictionary.summable !== false;
  return (
    <>
      <section aria-label="Amount">
        <div className="type-title tabular-nums">{amount(target.policy ? own : trace.amount)}</div>
        {target.policy && <p className="type-small text-text-2">Policy {target.policy}. {additive && `The whole book is ${amount(trace.amount)}.`}</p>}
        <p className="type-small text-text-2">{[units && `In ${units}`, `from ${trace.file}`].filter(Boolean).join(", ")}</p>
      </section>
      {trace.expression && (
        <Part title="Formula in words">
          {trace.description && <p>{prose(trace.description)}</p>}
          <details>
            <summary className="type-small cursor-pointer text-text-2">Formula as written in the code</summary>
            <code className="type-small mt-2 block overflow-x-auto rounded-md bg-surface-2 p-2">{trace.formula} = {trace.expression}</code>
          </details>
        </Part>
      )}
      {trace.terms.length > 0 && (
        <Part title="Adds up from" note="Columns of the same step. Unresolved is what they leave over.">
          <Rows
            heads={["Column", "Amount"]}
            rows={[
              ...trace.terms.map((term): Row => ({
                key: term.output,
                label: <>{term.sign < 0 ? "less " : "plus "}<Follow onClick={() => follow(term.output, trace.step)}>{columnLabel(term.output)}</Follow></>,
                title: variableHint(term.output),
                values: [amount(term.amount)],
              })),
              { key: "sum", label: "Sum", values: [amount(trace.terms_sum)], strong: true },
              { key: "gap", label: "Unresolved", values: [amount(residual(trace.terms_gap, trace.amount))] },
            ]}
          />
        </Part>
      )}
      {trace.components.length > 0 && (
        <Part title="The formula reads" note="A column read at another step is not part of a sum at this one.">
          <Rows
            heads={["Column", "Step", "Amount"]}
            rows={trace.components.map((part) => ({
              key: `${part.name} ${part.step}`,
              title: [prose(part.description), variableHint(part.output ?? part.name)].filter(Boolean).join("\n"),
              label: part.output ? <Follow onClick={() => follow(part.output!, part.step)}>{columnLabel(part.output)}</Follow> : readable(part.name),
              values: [String(part.step), part.output ? amount(part.amount) : "not written out"],
            }))}
          />
        </Part>
      )}
      {target.policy ? null : trace.evidence ? <Policies trace={trace} /> : additive && !target.path && trace.amount !== null && <Heaviest target={target} of={trace.amount} />}
      {trace.tables.length > 0 && (
        <Part title="Inputs it used" note="Tables the formula reads, directly or through other formulas, with the fingerprint (SHA-256) of what the run read.">
          <Rows heads={["Table", "File", "Content"]} rows={trace.tables.map((table) => ({
            key: table.name, label: tableLabel(table.name), title: variableHint(table.name), values: [table.file, <span key="sha" title={table.sha256}>{table.sha256.slice(0, 12)}…</span>],
          }))} />
        </Part>
      )}
      {trace.replica && trace.replica.policies.length > 0 && <Replica replica={trace.replica} />}
      {trace.notes.length > 0 && <Notice>{trace.notes.filter((note) => !/^(No policy evidence|The per-policy file holds)/.test(note)).map((note) => <div key={note}>{note}</div>)}</Notice>}
    </>
  );
}

function Policies({ trace }: { trace: Trace }) {
  const found = trace.evidence!;
  const shown = found.rows.length;
  return (
    <Part
      title="Policies that weigh most"
      note={`${found.policies} policies in ${found.file}${found.missing ? `; ${found.missing} without an amount, in no total` : ""}. ${shown ? "The largest come first." : "They are not listed."}`}
    >
      <Rows
        heads={["Policy", "Amount"]}
        rows={[
          ...found.rows.map((row, index): Row => ({
            key: `policy ${index}`,
            label: String(row.Policy_Number),
            values: [amount(row[trace.measure] as number | null)],
          })),
          ...(found.total === null ? [] : [
            ...(found.other === null ? [] : [{ key: "other", label: `Other policies (${found.policies - shown})`, values: [amount(residual(found.other, found.total))] }]),
            { key: "total", label: "All policies", values: [amount(found.total)], strong: true },
            { key: "unresolved", label: "Unresolved", values: [amount(residual(found.unresolved, trace.amount))] },
          ]),
        ]}
      />
    </Part>
  );
}

function Replica({ replica }: { replica: NonNullable<Trace["replica"]> }) {
  const command = `avk replicate "${replica.run_file}" --policies ${replica.policies.join(" ")} --output replica.xlsx`;
  return (
    <Part title="Check these policies in Excel" note="Run this in the folder of the run file. It writes a workbook that recalculates them with live formulas.">
      <div className="flex items-center gap-2">
        <code className="type-small min-w-0 flex-1 overflow-x-auto rounded-md bg-surface-2 p-2">{command}</code>
        <Button size="sm" icon={<Copy size={14} />} onClick={() => void navigator.clipboard.writeText(command)}>Copy</Button>
      </div>
    </Part>
  );
}

const amount = (value: number | null) => (value === null ? "blank" : fmtNumber(value));

/** A difference that is only rounding of the amount it belongs to reads as zero. */
export function residual(value: number | null, of: number | null): number | null {
  return value !== null && Math.abs(value) <= 1e-9 * Math.max(1, Math.abs(of ?? 0)) ? 0 : value;
}

interface Row { key: string; label: ReactNode; values: ReactNode[]; strong?: boolean; title?: string }

function Part({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h3 className="type-subhead">{title}</h3>
      {note && <p className="type-small text-text-2">{note}</p>}
      {children}
    </section>
  );
}

function Rows({ heads, rows }: { heads: string[]; rows: Row[] }) {
  return (
    <table className="grid-table w-full">
      <thead>
        <tr>{heads.map((head, index) => <th key={head} className={index ? "num" : ""}>{head}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key} title={row.title} className={cn(row.strong && "font-medium")}>
            <td>{row.label}</td>
            {row.values.map((value, index) => <td key={index} className="num">{value}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Follow({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return <button type="button" onClick={onClick} className="text-accent underline-offset-2 hover:underline">{children}</button>;
}
