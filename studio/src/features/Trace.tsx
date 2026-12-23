import { ArrowLeft, Copy } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTrace, type Trace, type TraceTarget } from "@/api/traces";
import { Button, Dialog, Field, Input, Notice, Spinner } from "@/components/ui";
import { cn, fmtNumber } from "@/lib/format";
import { columnLabel, inCurrency, productLabel, prose, readable, tableLabel, variableHint } from "@/lib/labels";

/** An amount that opens where it comes from. `paths` is the number of economic paths behind it. */
export function TraceButton({ target, title, children }: { target: TraceTarget & { paths?: number }; title?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const { paths = 1, ...first } = target;
  return (
    <>
      <button
        type="button"
        title={title ?? variableHint(target.measure)}
        aria-haspopup="dialog"
        aria-label={`Trace ${columnLabel(target.measure)}`}
        onClick={() => setOpen(true)}
        className="flex min-w-0 rounded-xl text-left *:w-full hover:bg-surface-2"
      >
        {children}
      </button>
      {open && <TraceDialog first={first} paths={paths} onClose={() => setOpen(false)} />}
    </>
  );
}

function TraceDialog({ first, paths, onClose }: { first: TraceTarget; paths: number; onClose: () => void }) {
  const [trail, setTrail] = useState([first]);
  const [path, setPath] = useState("");
  const [typed, setTyped] = useState("");
  const current = { ...trail[trail.length - 1], path };
  const needsPath = paths > 1 && !path;
  const trace = useTrace(needsPath ? null : current);
  const follow = (measure: string, step: number) => setTrail([...trail, { ...first, measure, step }]);
  return (
    <Dialog
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title={columnLabel(current.measure)}
      description={`${productLabel(current.product)} · ${current.case} · projection step ${current.step}${path ? ` · path ${path}` : ""}`}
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
        {trace.isLoading && <Spinner label="Tracing…" />}
        {trace.error && <Notice tone="error">{trace.error.message}</Notice>}
        {trace.data && <Body trace={trace.data} follow={follow} />}
      </div>
    </Dialog>
  );
}

function Body({ trace, follow }: { trace: Trace; follow: (measure: string, step: number) => void }) {
  const units = inCurrency(String(trace.dictionary.units ?? ""), trace.currency);
  return (
    <>
      <section aria-label="Amount">
        <div className="type-title tabular-nums">{amount(trace.amount)}</div>
        <p className="type-small text-text-2">{[units && `In ${units}`, `from ${trace.file}`].filter(Boolean).join(", ")}</p>
      </section>
      {trace.expression && (
        <Part title="Formula">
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
      {trace.evidence && <Policies trace={trace} />}
      {trace.tables.length > 0 && (
        <Part title="Tables it looks up" note="Contents as the run read them (SHA-256).">
          <Rows heads={["Table", "File", "Content"]} rows={trace.tables.map((table) => ({
            key: table.name, label: tableLabel(table.name), title: variableHint(table.name), values: [table.file, <span key="sha" title={table.sha256}>{table.sha256.slice(0, 12)}…</span>],
          }))} />
        </Part>
      )}
      {trace.replica && trace.replica.policies.length > 0 && <Replica replica={trace.replica} />}
      {trace.notes.length > 0 && <Notice>{trace.notes.map((note) => <div key={note}>{note}</div>)}</Notice>}
    </>
  );
}

function Policies({ trace }: { trace: Trace }) {
  const found = trace.evidence!;
  const shown = found.rows.length;
  return (
    <Part
      title="Policies"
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
