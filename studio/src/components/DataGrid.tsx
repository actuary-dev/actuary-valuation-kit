import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Search } from "lucide-react";
import type { ReactNode } from "react";
import type { TablePage } from "@/api/types";
import { cn, columnFormat, fmtNumber, isCode } from "@/lib/format";
import { columnLabel, variableHint } from "@/lib/labels";
import { Input, Num, Spinner } from "./ui";

export interface GridState {
  offset: number;
  limit: number;
  q: string;
  sort: string | null;
  desc: boolean;
}

export const initialGrid = (limit = 100): GridState => ({ offset: 0, limit, q: "", sort: null, desc: false });

/** A read-only, server-paged table with search, sorting and optional row selection. */
export function DataGrid({
  page,
  state,
  onState,
  loading,
  selectable,
  selected,
  onSelect,
  keyColumn,
  height = "60vh",
  toolbar,
  what = "rows",
  columnTitle,
  numberFormat,
  wrap,
  onFigure,
}: {
  page: TablePage | undefined;
  state: GridState;
  onState: (state: GridState) => void;
  loading?: boolean;
  selectable?: boolean;
  selected?: Set<string>;
  onSelect?: (keys: string[]) => void;
  keyColumn?: string;
  height?: string;
  numberFormat?: (column: string, index: number) => ((value: number) => string) | undefined;
  wrap?: string[];
  toolbar?: ReactNode;
  /** What a row is, for the count and the empty state. */
  what?: string;
  columnTitle?: (column: string) => string | undefined;
  /** Makes every amount a button that opens where it comes from. */
  onFigure?: (column: string, row: unknown[]) => void;
}) {
  const columns = page?.columns ?? [];
  const keyIndex = keyColumn ? columns.indexOf(keyColumn) : -1;
  const total = page?.total ?? 0;
  const last = Math.min(total, state.offset + state.limit);
  const pageKeys = keyIndex >= 0 ? (page?.rows ?? []).map((row) => String(row[keyIndex])) : [];
  const allOnPage = pageKeys.length > 0 && pageKeys.every((key) => selected?.has(key));

  // One format per column: codes and counts as they are, amounts with aligned decimals.
  const formats = columns.map((column, i) => {
    if (page?.dtypes[column] === "int") return isCode(column) ? String : fmtNumber;
    return columnFormat((page?.rows ?? []).map((row) => row[i]));
  });

  const pick = (keys: string[], on: boolean) => {
    const next = new Set(selected);
    for (const key of keys) if (on) next.add(key); else next.delete(key);
    onSelect?.([...next]);
  };

  return (
    <div className="flex min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <div className="relative w-56">
          <Search size={14} className="absolute top-[9px] left-2.5 text-text-3" aria-hidden="true" />
          <Input value={state.q} placeholder="Search text columns" aria-label="Search text columns" className="h-8 pl-8" onChange={(e) => onState({ ...state, q: e.target.value, offset: 0 })} />
        </div>
        {toolbar}
        <div className="type-small ml-auto flex items-center gap-2 text-text-2">
          {loading && page && <span role="status">Loading…</span>}
          <span className="tabular-nums">
            {total ? `${(state.offset + 1).toLocaleString("en-GB")}–${last.toLocaleString("en-GB")} of ${total.toLocaleString("en-GB")} ${what}` : page ? `No ${what}` : ""}
          </span>
          <button className="rounded-md border border-border p-1 hover:bg-surface-2 disabled:opacity-40" disabled={state.offset === 0} onClick={() => onState({ ...state, offset: Math.max(0, state.offset - state.limit) })} aria-label="Previous page">
            <ChevronLeft size={16} />
          </button>
          <button className="rounded-md border border-border p-1 hover:bg-surface-2 disabled:opacity-40" disabled={last >= total} onClick={() => onState({ ...state, offset: state.offset + state.limit })} aria-label="Next page">
            <ChevronRight size={16} />
          </button>
        </div>
      </div>
      <div className="scroll-thin min-h-0 overflow-auto" style={{ maxHeight: height }}>
        {!page && loading && <Spinner label={`Loading the ${what}`} />}
        {page && !page.rows.length && <p className="type-small px-4 py-8 text-center text-text-2">{state.q ? `Nothing matches “${state.q}”.` : `There are no ${what} here.`}</p>}
        <table className={cn("grid-table wrap-heads w-full", !page?.rows.length && "hidden")}>
          <thead>
            <tr>
              {selectable && (
                <th className="w-8">
                  <input type="checkbox" checked={allOnPage} onChange={() => pick(pageKeys, !allOnPage)} aria-label="Select page" />
                </th>
              )}
              {columns.map((column) => {
                const numeric = page?.dtypes[column] === "int" || page?.dtypes[column] === "float";
                const sorted = state.sort === column;
                return (
                  <th key={column} className={cn("align-bottom", numeric && "num")} title={[columnTitle?.(column), variableHint(column)].filter(Boolean).join("\n")} aria-sort={sorted ? (state.desc ? "descending" : "ascending") : undefined}>
                    <button className="inline-flex items-center gap-1 hover:text-text" onClick={() => onState({ ...state, sort: column, desc: sorted ? !state.desc : false, offset: 0 })}>
                      {sorted && numeric && (state.desc ? <ArrowDown size={12} aria-hidden="true" /> : <ArrowUp size={12} aria-hidden="true" />)}
                      {columnLabel(column)}
                      {sorted && !numeric && (state.desc ? <ArrowDown size={12} aria-hidden="true" /> : <ArrowUp size={12} aria-hidden="true" />)}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {(page?.rows ?? []).map((row, index) => {
              const key = keyIndex >= 0 ? String(row[keyIndex]) : String(index);
              const on = selected?.has(key);
              return (
                <tr key={`${key}-${index}`} className={on ? "bg-accent-soft" : undefined}>
                  {selectable && (
                    <td>
                      <input type="checkbox" checked={!!on} onChange={() => pick([key], !on)} aria-label={`Select ${key}`} />
                    </td>
                  )}
                  {row.map((value, i) => {
                    const numeric = typeof value === "number";
                    const format = numberFormat?.(columns[i], index) ?? formats[i];
                    return (
                      <td key={columns[i]} className={cn(numeric && "num", wrap?.includes(columns[i]) && "min-w-48 whitespace-normal")} title={value === null ? "No value" : numeric ? undefined : String(value)}>
                        {numeric && page?.dtypes[columns[i]] === "int" ? formats[i](value) : numeric && onFigure ? <button type="button" aria-haspopup="dialog" aria-label={`Why: ${columnLabel(columns[i])}`} tabIndex={-1} onClick={() => onFigure(columns[i], row)} className="cursor-pointer decoration-dotted underline-offset-4 hover:underline"><Num value={value} format={format} /></button> : numeric ? <Num value={value} format={format} /> : value === null || value === "" ? <span className="text-text-3" aria-label="No value" /> : String(value)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
