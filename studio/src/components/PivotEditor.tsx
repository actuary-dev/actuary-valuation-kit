import { Download, LineChart as ChartIcon, RotateCcw, Rows3, Table2, Wand2 } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import type { Cell, FieldInfo } from "@/api/types";
import { cn, download, exact, shown, toCsv } from "@/lib/format";
import { readable, variableHint } from "@/lib/labels";
import { LineChart } from "./LineChart";
import { BulkDialog, TableEditor, type Dtypes } from "./TableEditor";
import { Button, Segmented, Select, Tip } from "./ui";

const numeric = (dtype?: string) => dtype === "int" || dtype === "float";

/** The long tables AVK stores (key columns, then `value`) shown as a grid: rows by the
 * remaining keys, one column per pivot key; edits go back to the long rows exactly. */
export function PivotEditor({
  name,
  columns,
  dtypes,
  base,
  rows,
  onChange,
  onReset,
  defaultPivot,
  fields,
  height = "62vh",
}: {
  name: string;
  columns: string[];
  dtypes: Dtypes;
  base: Cell[][];
  rows: Cell[][];
  onChange: (rows: Cell[][], columns?: string[]) => void;
  onReset?: () => void;
  defaultPivot?: string;
  fields?: FieldInfo[];
  height?: string;
}) {
  const valueIndex = columns.length - 1;
  const keys = columns.slice(0, valueIndex);
  const pivotable = columns[valueIndex] === "value" && keys.length >= 1 && numeric(dtypes.value);
  const guess = defaultPivot && keys.includes(defaultPivot) ? defaultPivot : (["field", "channel", "smoker", "sex", "frequency", "key"].find((k) => keys.includes(k)) ?? keys[keys.length - 1]);
  const [pivot, setPivot] = useState<string>(guess ?? "");
  const [view, setView] = useState<"grid" | "rows" | "chart">(pivotable ? "grid" : "rows");
  const [bulk, setBulk] = useState(false);
  const rowKeys = keys.filter((k) => k !== pivot);
  const [sliceKey, ...restKeys] = rowKeys.length > 1 ? [rowKeys[rowKeys.length - 1], ...rowKeys.slice(0, -1)] : [null, ...rowKeys];
  const sliceIndex = sliceKey ? columns.indexOf(sliceKey) : -1;
  const sliceValues = useMemo(() => (sliceIndex >= 0 ? Array.from(new Set(rows.map((r) => exact(r[sliceIndex])))) : []), [rows, sliceIndex]);
  const [slice, setSlice] = useState<string>("");
  const activeSlice = sliceIndex >= 0 ? (sliceValues.includes(slice) ? slice : sliceValues[0]) : null;

  const grid = useMemo(() => {
    if (!pivotable || !pivot) return null;
    const p = columns.indexOf(pivot);
    const r = restKeys.map((k) => columns.indexOf(k));
    const cols: string[] = [];
    const rowOrder: string[] = [];
    const rowLabels = new Map<string, Cell[]>();
    const cell = new Map<string, number>();
    rows.forEach((row, index) => {
      if (sliceIndex >= 0 && exact(row[sliceIndex]) !== activeSlice) return;
      const c = exact(row[p]);
      const rk = r.map((i) => exact(row[i])).join(" · ");
      if (!cols.includes(c)) cols.push(c);
      if (!rowLabels.has(rk)) {
        rowLabels.set(rk, r.map((i) => row[i]));
        rowOrder.push(rk);
      }
      cell.set(`${rk}\u0000${c}`, index);
    });
    return { cols, rowOrder, rowLabels, cell };
  }, [pivotable, pivot, columns, rows, restKeys, sliceIndex, activeSlice]);

  const sameShape = base.length === rows.length;
  const fieldRules = useMemo(() => new Map((fields ?? []).map((f) => [f.name, f])), [fields]);

  const setValue = (index: number, text: string) => {
    const next = rows.map((row) => row.slice());
    next[index][valueIndex] = text.trim() === "" ? null : Number.isFinite(Number(text)) ? Number(text) : text;
    onChange(next);
  };

  const ruleFor = (rowKey: string, colKey: string): FieldInfo | undefined => (pivot === "field" ? fieldRules.get(colKey) : fieldRules.get(rowKey));
  const problem = (rule: FieldInfo | undefined, value: Cell): string | null => {
    if (!rule || typeof value !== "number") return null;
    if (rule.allowed && !rule.allowed.includes(value)) return `Allowed: ${rule.allowed.join(", ")}`;
    if (rule.minimum !== null && (rule.minimum_open ? value <= rule.minimum : value < rule.minimum)) return `Must be ${rule.minimum_open ? ">" : "≥"} ${rule.minimum}`;
    if (rule.maximum !== null && (rule.maximum_open ? value >= rule.maximum : value > rule.maximum)) return `Must be ${rule.maximum_open ? "<" : "≤"} ${rule.maximum}`;
    return null;
  };

  const chart = useMemo(() => {
    if (!grid) return null;
    const x = grid.rowOrder.map((k) => (Number.isFinite(Number(k)) ? Number(k) : k));
    const series = grid.cols.slice(0, 8).map((c) => ({
      name: c,
      values: grid.rowOrder.map((rk) => {
        const i = grid.cell.get(`${rk}\u0000${c}`);
        const v = i === undefined ? null : rows[i][valueIndex];
        return typeof v === "number" ? v : null;
      }),
    }));
    return { x, series };
  }, [grid, rows, valueIndex]);

  return (
    <div className="flex min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border bg-surface-2/50 px-3 py-2">
        <Segmented
          label="Table view"
          value={view}
          onChange={setView}
          options={[
            ...(pivotable ? ([["grid", <span key="g" className="inline-flex items-center gap-1"><Table2 size={13} /> Grid</span>]] as ["grid", ReactNode][]) : []),
            ["rows", <span key="r" className="inline-flex items-center gap-1"><Rows3 size={13} /> Rows</span>],
            ...(pivotable ? ([["chart", <span key="c" className="inline-flex items-center gap-1"><ChartIcon size={13} /> Chart</span>]] as ["chart", ReactNode][]) : []),
          ]}
        />
        {pivotable && view !== "rows" && (
          <>
            <span className="type-caption ml-2 text-text-2">Columns by</span>
            <Select label="Columns by" className="h-8 w-36" value={pivot} onChange={setPivot} options={keys.map((k): [string, string] => [k, readable(k)])} />
            {sliceKey && (
              <>
                <span className="type-caption text-text-2">{readable(sliceKey)}</span>
                <Select label={readable(sliceKey)} className="h-8 w-40" value={activeSlice ?? ""} onChange={setSlice} options={sliceValues} />
              </>
            )}
            <Button size="sm" className="ml-auto" icon={<Wand2 size={13} />} onClick={() => setBulk(true)}>
              Adjust values
            </Button>
            <Button size="sm" icon={<Download size={13} />} onClick={() => download(`${name}.csv`, toCsv(columns, rows))}>
              Download CSV
            </Button>
          </>
        )}
      </div>
      <BulkDialog open={bulk} onClose={() => setBulk(false)} columns={columns} dtypes={dtypes} rows={rows} onApply={onChange} />
      {view === "rows" || !grid ? (
        <TableEditor name={name} columns={columns} dtypes={dtypes} base={base} rows={rows} onChange={onChange} onReset={onReset} height={height} />
      ) : view === "chart" && chart ? (
        <div className="p-4">
          <LineChart x={chart.x} series={chart.series} xLabel={restKeys.map(readable).join(" · ") || "Row"} />
          {grid.cols.length > 8 && <div className="type-caption mt-2 font-normal text-text-2">The first 8 of {grid.cols.length} columns are drawn.</div>}
        </div>
      ) : (
        <>
          <div className="scroll-thin min-h-0 overflow-auto" style={{ maxHeight: height }}>
            <table className="grid-table w-full">
              <thead>
                <tr>
                  {restKeys.map((k) => (
                    <th key={k} title={variableHint(k)}>{readable(k)}</th>
                  ))}
                  {!restKeys.length && <th title={variableHint(pivot)}>{readable(pivot)}</th>}
                  {pivot !== "field" && fields?.length ? <th>Meaning</th> : null}
                  {grid.cols.map((c) => {
                    const rule = pivot === "field" ? fieldRules.get(c) : undefined;
                    return (
                      <th key={c} className="num" title={pivot === "field" ? [rule?.meaning, variableHint(c)].filter(Boolean).join("\n") : undefined}>
                        {pivot === "field" ? readable(c) : c}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {grid.rowOrder.map((rk) => {
                  const labels = grid.rowLabels.get(rk) ?? [];
                  const rowRule = pivot !== "field" ? fieldRules.get(rk) : undefined;
                  return (
                    <tr key={rk}>
                      {labels.map((label, i) => (
                        <td key={i} className="font-medium">
                          {exact(label)}
                        </td>
                      ))}
                      {!restKeys.length && <td className="font-medium">Value</td>}
                      {pivot !== "field" && fields?.length ? (
                        <td className="max-w-[28rem] truncate text-text-2" title={rowRule?.meaning}>
                          {rowRule ? (
                            <>
                              <span className="type-caption mr-1 rounded bg-surface-2 px-1.5 py-0.5">{rowRule.kind}</span>
                              {rowRule.meaning}
                            </>
                          ) : null}
                        </td>
                      ) : null}
                      {grid.cols.map((c) => {
                        const index = grid.cell.get(`${rk}\u0000${c}`);
                        if (index === undefined) return <td key={c} title="No value stored" />;
                        const value = rows[index][valueIndex];
                        const changed = !sameShape || base[index]?.[valueIndex] !== value;
                        const issue = problem(ruleFor(rk, c), value);
                        const input = (
                          <input
                            className={cn("cell-input", issue && "border-neg text-neg")}
                            defaultValue={shown(value)}
                            title={exact(value)}
                            aria-label={`${rk}, ${c}`}
                            aria-invalid={!!issue}
                            key={`${index}-${exact(value)}`}
                            onBlur={(e) => e.target.value !== shown(value) && setValue(index, e.target.value)}
                            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                          />
                        );
                        return (
                          <td key={c} className={cn("py-0.5", changed && "edited")} title={changed && sameShape ? `Stored: ${exact(base[index]?.[valueIndex])}` : undefined}>
                            {issue ? <Tip content={issue}>{input}</Tip> : input}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {onReset && (
            <div className="flex justify-end border-t border-border px-3 py-2">
              <Button size="sm" variant="ghost" icon={<RotateCcw size={13} />} onClick={onReset}>
                Back to the stored values
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
