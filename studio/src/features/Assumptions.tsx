import { AlertTriangle, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { useInputTable } from "@/api/client";
import type { InputInfo, TableInfo } from "@/api/types";
import { PivotEditor } from "@/components/PivotEditor";
import { Chip, Input, Notice, PageHeader, Spinner, StatusChip, Toggle, Unread } from "@/components/ui";
import { useRunSetup } from "@/hooks/useRunSetup";
import { cn } from "@/lib/format";
import { productLabel, readable, tableLabel, variableHint } from "@/lib/labels";
import { NeedRunFile } from "@/shell/Shell";

const ORDER = ["Mortality and morbidity", "Persistency", "Expenses and commission", "Interest and economic", "Factors and scales", "Reinsurance", "Product features", "Parameters", "Analysis", "Other"];

export function AssumptionsScreen() {
  return (
    <NeedRunFile>
      <AssumptionsBody />
    </NeedRunFile>
  );
}

function AssumptionsBody() {
  const s = useRunSetup();
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [onlyRead, setOnlyRead] = useState(true);
  const inputs = useMemo(() => (s.description.data?.inputs ?? []).filter((i) => i.category !== "Model points"), [s.description.data]);
  const shown = inputs.filter((i) => (!onlyRead || i.products.length > 0) && (!query || `${i.name} ${tableLabel(i.name)}`.toLowerCase().includes(query.trim().toLowerCase())));
  const groups = ORDER.map((category) => [category, shown.filter((i) => i.category === category)] as const).filter(([, items]) => items.length);
  const active = inputs.find((i) => i.name === selected) ?? groups[0]?.[1][0];
  const info = s.productInfo.flatMap((p) => p.tables).find((t) => t.name === active?.name);
  return (
    <div className="flex h-full flex-col gap-4">
      <PageHeader title="Assumptions" subtitle="Press a figure to change it, or Adjust values for many at once. Then press Check and run: the result says what your change did. A run gets its own copy, and the stored tables stay as they are." />
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 @3xl/main:grid-cols-[var(--list-width)_minmax(0,1fr)]">
        <div className="flex max-h-72 min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface @3xl/main:max-h-none">
          <div className="flex flex-col gap-2 border-b border-border p-3">
            <div className="relative">
              <Search size={14} className="absolute top-[9px] left-2.5 text-text-3" aria-hidden="true" />
              <Input className="h-8 pl-8" placeholder="Find a table" aria-label="Find a table" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
            <Toggle checked={onlyRead} onChange={setOnlyRead} label="Only tables this run reads" />
          </div>
          <div className="scroll-thin min-h-0 flex-1 overflow-auto p-2">
            {groups.map(([category, items]) => (
              <div key={category} className="mb-2">
                <div className="type-overline px-2 py-1 text-text-2">{category}</div>
                {items.map((item) => (
                  <ListItem key={item.name} item={item} active={item.name === active?.name} edited={!!s.draft.tables[item.name]} only={s.productInfo.length === 1 ? s.productInfo[0].code : null} onClick={() => setSelected(item.name)} />
                ))}
              </div>
            ))}
          </div>
        </div>
        <div className="min-w-0">{active ? <TableDetail key={active.name} input={active} info={info} /> : <Notice>{query ? `No table matches “${query}”.` : "This run reads no assumption table."}</Notice>}</div>
      </div>
    </div>
  );
}

function ListItem({ item, active, edited, only, onClick }: { item: InputInfo; active: boolean; edited: boolean; only: string | null; onClick: () => void }) {
  return (
    <button onClick={onClick} aria-current={active || undefined} className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-surface-2", active && "bg-accent-soft text-accent-text")}>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-medium" title={variableHint(item.name)}>{tableLabel(item.name)}</span>
        {(item.products.length !== 1 || item.products[0] !== only) && <span className="type-caption block truncate font-normal text-text-2">{item.products.length ? item.products.map(productLabel).join(", ") : "Not read by this run"}</span>}
      </span>
      {!item.exists && item.source !== "sql" && <AlertTriangle size={13} className="shrink-0 text-warn" aria-label="Its file is missing" />}
      {edited && <span className="size-2 shrink-0 rounded-full bg-[var(--edit-border)]" role="img" aria-label="Edited" title="Edited" />}
    </button>
  );
}

function TableDetail({ input, info }: { input: InputInfo; info?: TableInfo }) {
  const s = useRunSetup();
  const table = useInputTable(s.workspace, s.runFile, input.name, { limit: 20000 });
  const edit = s.draft.tables[input.name];
  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface">
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
        <h2 className="type-title mr-2" title={variableHint(input.name)}>{tableLabel(input.name)}</h2>
        {edit && <StatusChip status="edited" />}
        {input.format && <Chip>{input.format.length <= 7 ? input.format.toUpperCase() : readable(input.format)}</Chip>}
        {info?.kinds.map((k) => <Chip key={k}>{readable(k)}</Chip>)}
        {info?.units.map((u) => <Chip key={u}>{readable(u)}</Chip>)}
        {input.path && <div className="type-caption w-full truncate font-normal text-text-2" title={input.path}>From {input.path.split(/[\\/]/).slice(-1)[0]}</div>}
        {info && info.columns.length > 0 && <div className="type-caption w-full font-normal text-text-2">Columns read: {info.columns.map(readable).join(", ")}</div>}
      </div>
      {!table.data ? (
        table.error ? <div className="p-4"><Unread what="This table" error={table.error} retry={table.refetch} busy={table.isFetching} /></div> : <Spinner label="Loading the table" />
      ) : !table.data.editable ? (
        <div className="p-4">
          <Notice tone="warn">This table has {table.data.total.toLocaleString("en-GB")} rows, too many to edit here. Change its file in the workspace instead.</Notice>
        </div>
      ) : (
        <PivotEditor
          name={input.name}
          columns={edit?.columns ?? table.data.columns}
          dtypes={table.data.dtypes}
          base={table.data.rows}
          rows={edit?.rows ?? table.data.rows}
          fields={info?.fields}
          height="calc(100vh - 330px)"
          onChange={(rows, columns) => s.setTable(input.name, { columns: columns ?? edit?.columns ?? table.data!.columns, rows })}
          onReset={edit ? () => s.setTable(input.name, null) : undefined}
        />
      )}
    </div>
  );
}
