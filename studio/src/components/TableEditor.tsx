import { Download, Plus, RotateCcw, Trash2, Upload, Wand2 } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import type { Cell } from "@/api/types";
import { cn, download, exact, parseCsv, shown, toCsv } from "@/lib/format";
import { readable } from "@/lib/labels";
import { Button, Dialog, Field, NumberInput, Notice, Select } from "./ui";

export type Dtypes = Record<string, "int" | "float" | "bool" | "text">;

const numeric = (dtype?: string) => dtype === "int" || dtype === "float";

function coerce(text: string, dtype?: string): Cell {
  if (text.trim() === "") return null;
  if (numeric(dtype)) {
    const number = Number(text);
    return Number.isFinite(number) ? number : text;
  }
  return text;
}

/** Rows of a stored table, editable cell by cell, with whole-column tools. */
export function TableEditor({
  name,
  columns,
  dtypes,
  base,
  rows,
  onChange,
  onReset,
  height = "62vh",
  allowRows = true,
}: {
  name: string;
  columns: string[];
  dtypes: Dtypes;
  base: Cell[][];
  rows: Cell[][];
  onChange: (rows: Cell[][], columns?: string[]) => void;
  onReset?: () => void;
  height?: string;
  allowRows?: boolean;
}) {
  const [bulk, setBulk] = useState(false);
  // The dialog holds what was pasted and why it was refused; closed, it holds nothing.
  const [paste, setPaste] = useState<{ text: string; problem?: string } | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const sameShape = base.length === rows.length;
  const edited = (r: number, c: number) => !sameShape || base[r]?.[c] !== rows[r]?.[c];
  const changed = useMemo(() => {
    if (!sameShape) return null;
    let n = 0;
    rows.forEach((row, r) => row.forEach((v, c) => (base[r]?.[c] !== v ? n++ : 0)));
    return n;
  }, [rows, base, sameShape]);

  const setCell = (r: number, c: number, text: string) => {
    const next = rows.map((row) => row.slice());
    next[r][c] = coerce(text, dtypes[columns[c]]);
    onChange(next);
  };

  const importCsv = (text: string) => {
    const parsed = parseCsv(text);
    if (!parsed.columns.length || !parsed.rows.length)
      return setPaste({ text, problem: parsed.columns.length ? "There are no rows under the header row." : "There is no header row. Paste the column names in the first line." });
    const typed = parsed.rows.map((row) => parsed.columns.map((col, i) => coerce(row[i] ?? "", dtypes[col])));
    onChange(typed, parsed.columns);
    setPaste(null);
  };

  return (
    <div className="flex min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <Button size="sm" icon={<Wand2 size={13} />} onClick={() => setBulk(true)}>
          Adjust a column
        </Button>
        {allowRows && (
          <Button size="sm" icon={<Plus size={13} />} onClick={() => onChange([...rows, columns.map(() => null)])}>
            Add a row
          </Button>
        )}
        <Button size="sm" icon={<Upload size={13} />} onClick={() => setPaste({ text: "" })}>
          Paste or upload CSV
        </Button>
        <Button size="sm" icon={<Download size={13} />} onClick={() => download(`${name}.csv`, toCsv(columns, rows))}>
          Download CSV
        </Button>
        {onReset && (
          <Button size="sm" variant="ghost" icon={<RotateCcw size={13} />} onClick={onReset}>
            Back to the stored values
          </Button>
        )}
        <span className="type-caption ml-auto font-normal text-text-2">
          {rows.length.toLocaleString("en-GB")} {rows.length === 1 ? "row" : "rows"} · {changed === null ? "rows added or removed" : changed ? `${changed} ${changed === 1 ? "value" : "values"} changed` : "nothing changed"}
        </span>
      </div>
      <div className="scroll-thin min-h-0 overflow-auto" style={{ maxHeight: height }}>
        <table className="grid-table w-full">
          <thead>
            <tr>
              <th className="w-10" aria-label="Row number" />
              {columns.map((c) => (
                <th key={c} title={c} className={cn("align-bottom", numeric(dtypes[c]) && "num")}>
                  {readable(c)}
                  {readable(c) !== c && <span className="identifier block">{c}</span>}
                </th>
              ))}
              {allowRows && <th className="w-8" aria-label="Delete" />}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                <td className="text-text-2 tabular-nums">{r + 1}</td>
                {row.map((value, c) => (
                  <td key={c} className={cn("py-0.5", edited(r, c) && "edited")} title={sameShape && edited(r, c) ? `Stored: ${exact(base[r]?.[c])}` : undefined}>
                    <input className={cn("cell-input", !numeric(dtypes[columns[c]]) && "text-left")} defaultValue={shown(value)} title={exact(value)} aria-label={`${readable(columns[c])}, row ${r + 1}`} key={`${r}-${c}-${exact(value)}`} onBlur={(e) => e.target.value !== shown(value) && setCell(r, c, e.target.value)} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
                  </td>
                ))}
                {allowRows && (
                  <td>
                    <button className="rounded p-1 text-text-3 hover:bg-neg-soft hover:text-neg" onClick={() => onChange(rows.filter((_, i) => i !== r))} aria-label={`Delete row ${r + 1}`} title="Delete this row">
                      <Trash2 size={13} />
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <BulkDialog open={bulk} onClose={() => setBulk(false)} columns={columns} dtypes={dtypes} rows={rows} onApply={onChange} />
      <Dialog
        open={!!paste}
        onOpenChange={(next) => !next && setPaste(null)}
        title="Replace the table from CSV"
        description="Paste CSV, or cells copied from Excel, with the column names in the first row. Or choose a file. The whole table is replaced, and the check before the run validates it."
        wide
        footer={
          <>
            <input
              ref={file}
              type="file"
              accept=".csv,.txt"
              className="hidden"
              onChange={async (e) => {
                const chosen = e.target.files?.[0];
                e.target.value = "";
                if (chosen) importCsv(await chosen.text());
              }}
            />
            <Button onClick={() => file.current?.click()} icon={<Upload size={14} />}>
              Choose a file
            </Button>
            <Button variant="primary" onClick={() => importCsv(paste?.text ?? "")}>
              Replace the table
            </Button>
          </>
        }
      >
        <textarea aria-label="Rows to paste" rows={14} value={paste?.text ?? ""} onChange={(e) => setPaste({ text: e.target.value })} className="w-full rounded-md border border-border bg-surface-2 p-3 font-mono text-[12px]" placeholder={columns.join(",")} />
        {paste?.problem && <Notice tone="error" className="mt-2"><div role="alert">{paste.problem}</div></Notice>}
      </Dialog>
    </div>
  );
}

const named = (columns: string[]) => columns.map((c): [string, string] => [c, readable(c) === c ? c : `${readable(c)} (${c})`]);

type Operation = "multiply" | "add" | "set" | "round";

export function BulkDialog({ open, onClose, columns, dtypes, rows, onApply }: { open: boolean; onClose: () => void; columns: string[]; dtypes: Dtypes; rows: Cell[][]; onApply: (rows: Cell[][]) => void }) {
  const numbers = columns.filter((c) => numeric(dtypes[c]));
  const [column, setColumn] = useState(numbers[numbers.length - 1] ?? "");
  const [operation, setOperation] = useState<Operation>("multiply");
  const [amount, setAmount] = useState<number | null>(1.1);
  const [whereColumn, setWhereColumn] = useState("");
  const [whereValue, setWhereValue] = useState("");
  const index = columns.indexOf(column);
  const where = columns.indexOf(whereColumn);
  const affected = rows.filter((row) => where < 0 || String(row[where]) === whereValue).length;
  const apply = () => {
    if (index < 0 || amount === null) return;
    onApply(
      rows.map((row) => {
        if (where >= 0 && String(row[where]) !== whereValue) return row;
        const value = row[index];
        if (typeof value !== "number" && operation !== "set") return row;
        const next = row.slice();
        const v = value as number;
        next[index] = operation === "multiply" ? v * amount : operation === "add" ? v + amount : operation === "set" ? amount : Number(v.toFixed(amount));
        return next;
      }),
    );
    onClose();
  };
  const keys = where >= 0 ? Array.from(new Set(rows.map((r) => String(r[where])))).slice(0, 200) : [];
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title="Adjust a column"
      description="One operation on every value of a numeric column, or only on the rows that match"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!column || amount === null || !affected} onClick={apply}>
            Apply to {affected.toLocaleString("en-GB")} {affected === 1 ? "row" : "rows"}
          </Button>
        </>
      }
    >
      {!numbers.length ? (
        <Notice tone="warn">This table has no numeric column.</Notice>
      ) : (
        <div className="grid grid-cols-2 gap-3">
          <Field label="Column">
            <Select value={column} onChange={setColumn} options={named(numbers)} />
          </Field>
          <Field label="Operation">
            <Select value={operation} onChange={(v) => setOperation(v as Operation)} options={[["multiply", "Multiply by"], ["add", "Add"], ["set", "Set to"], ["round", "Round to this many decimals"]]} />
          </Field>
          <Field label="Amount" className="col-span-2">
            <NumberInput value={amount} onChange={setAmount} />
          </Field>
          <Field label="Only rows where">
            <Select value={whereColumn} onChange={(v) => { setWhereColumn(v); setWhereValue(""); }} options={[["", "Every row"], ...named(columns.filter((c) => c !== column))]} />
          </Field>
          <Field label="Equals">
            <Select value={whereValue} disabled={where < 0} onChange={setWhereValue} options={[["", where < 0 ? "Every value" : "Choose a value"], ...keys.map((k): [string, string] => [k, k])]} />
          </Field>
        </div>
      )}
    </Dialog>
  );
}
