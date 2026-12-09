import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Search } from "lucide-react";
import type { ReactNode } from "react";
import type { Cell, TablePage } from "@/api/types";
import { cn, fmtNumber } from "@/lib/format";
import { Input } from "./ui";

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
  onToggle,
  keyColumn,
  height = "60vh",
  toolbar,
  columnTitle,
  rowClass,
}: {
  page: TablePage | undefined;
  state: GridState;
  onState: (state: GridState) => void;
  loading?: boolean;
  selectable?: boolean;
  selected?: Set<string>;
  onToggle?: (key: string, rows?: string[]) => void;
  keyColumn?: string;
  height?: string;
  toolbar?: ReactNode;
  columnTitle?: (column: string) => string | undefined;
  rowClass?: (row: Cell[]) => string | undefined;
}) {
  const columns = page?.columns ?? [];
  const keyIndex = keyColumn ? columns.indexOf(keyColumn) : -1;
  const total = page?.total ?? 0;
  const last = Math.min(total, state.offset + state.limit);
  const pageKeys = keyIndex >= 0 ? (page?.rows ?? []).map((row) => String(row[keyIndex])) : [];
  const allOnPage = pageKeys.length > 0 && pageKeys.every((key) => selected?.has(key));

  return (
    <div className="flex min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
        <div className="relative w-64">
          <Search size={14} className="absolute top-2.5 left-2.5 text-text-3" />
          <Input value={state.q} placeholder="Search text columns" className="h-8 pl-8" onChange={(e) => onState({ ...state, q: e.target.value, offset: 0 })} />
        </div>
        {toolbar}
        <div className="type-small ml-auto flex items-center gap-2 text-text-2">
          {loading && <span className="text-text-3">Loading…</span>}
          <span>
            {total ? `${(state.offset + 1).toLocaleString()}–${last.toLocaleString()} of ${total.toLocaleString()}` : "No rows"}
          </span>
          <button className="rounded p-1 hover:bg-surface-2 disabled:opacity-40" disabled={state.offset === 0} onClick={() => onState({ ...state, offset: Math.max(0, state.offset - state.limit) })} aria-label="Previous page">
            <ChevronLeft size={16} />
          </button>
          <button className="rounded p-1 hover:bg-surface-2 disabled:opacity-40" disabled={last >= total} onClick={() => onState({ ...state, offset: state.offset + state.limit })} aria-label="Next page">
            <ChevronRight size={16} />
          </button>
        </div>
      </div>
      <div className="scroll-thin min-h-0 overflow-auto" style={{ maxHeight: height }}>
        <table className="grid-table w-full">
          <thead>
            <tr>
              {selectable && (
                <th className="w-8">
                  <input type="checkbox" checked={allOnPage} onChange={() => onToggle?.("", allOnPage ? pageKeys.map((k) => `-${k}`) : pageKeys)} aria-label="Select page" />
                </th>
              )}
              {columns.map((column) => {
                const numeric = page?.dtypes[column] === "int" || page?.dtypes[column] === "float";
                return (
                  <th key={column} className={cn(numeric && "num")} title={columnTitle?.(column)}>
                    <button className="inline-flex items-center gap-1 hover:text-text" onClick={() => onState({ ...state, sort: column, desc: state.sort === column ? !state.desc : false, offset: 0 })}>
                      {column}
                      {state.sort === column && (state.desc ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}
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
                <tr key={`${key}-${index}`} className={cn(on && "bg-accent-soft", rowClass?.(row))}>
                  {selectable && (
                    <td>
                      <input type="checkbox" checked={!!on} onChange={() => onToggle?.(key)} aria-label={`Select ${key}`} />
                    </td>
                  )}
                  {row.map((value, i) => {
                    const numeric = typeof value === "number";
                    return (
                      <td key={columns[i]} className={cn(numeric && "num")} title={value === null ? "" : String(value)}>
                        {numeric ? fmtNumber(value) : value === null ? <span className="text-text-3">–</span> : String(value)}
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
