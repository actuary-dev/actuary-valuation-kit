import { AlertTriangle, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { useInputTable } from "@/api/client";
import type { InputInfo, TableInfo } from "@/api/types";
import { PivotEditor } from "@/components/PivotEditor";
import { Chip, Input, Notice, PageHeader, Spinner, Toggle } from "@/components/ui";
import { useRunSetup } from "@/hooks/useRunSetup";
import { cn, titleCase } from "@/lib/format";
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
  if (s.description.isLoading) return <Spinner />;
  const shown = inputs.filter((i) => (!onlyRead || i.products.length > 0) && (!query || i.name.includes(query.toLowerCase())));
  const groups = ORDER.map((category) => [category, shown.filter((i) => i.category === category)] as const).filter(([, items]) => items.length);
  const active = inputs.find((i) => i.name === selected) ?? shown[0];
  const info = s.productInfo.flatMap((p) => p.tables).find((t) => t.name === active?.name);
  return (
    <div className="flex h-full flex-col">
      <PageHeader title="Assumptions" subtitle="Every table the run reads: mortality, morbidity, lapses, expenses, commission, curves, scales, loadings and factors. Edited tables are written into the run's own folder." />
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[var(--list-width)_minmax(0,1fr)]">
        <div className="flex min-h-0 flex-col overflow-hidden rounded-xl border border-border bg-surface">
          <div className="flex flex-col gap-2 border-b border-border p-3">
            <div className="relative">
              <Search size={14} className="absolute top-2.5 left-2.5 text-text-3" />
              <Input className="h-8 pl-8" placeholder="Find a table" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
            <Toggle checked={onlyRead} onChange={setOnlyRead} label="Only tables this run reads" />
          </div>
          <div className="scroll-thin min-h-0 flex-1 overflow-auto p-2">
            {groups.map(([category, items]) => (
              <div key={category} className="mb-2">
                <div className="type-overline px-2 py-1 text-text-3">{category}</div>
                {items.map((item) => (
                  <ListItem key={item.name} item={item} active={item.name === active?.name} edited={!!s.draft.tables[item.name]} onClick={() => setSelected(item.name)} />
                ))}
              </div>
            ))}
          </div>
        </div>
        <div className="min-w-0">{active ? <TableDetail key={active.name} input={active} info={info} /> : <Notice>No table matches.</Notice>}</div>
      </div>
    </div>
  );
}

function ListItem({ item, active, edited, onClick }: { item: InputInfo; active: boolean; edited: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-surface-2", active && "bg-accent-soft text-accent-text")}>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13px] font-medium">{item.name}</span>
        <span className="type-caption block truncate font-normal text-text-3">{item.products.length ? item.products.map(titleCase).join(", ") : "not read by this run"}</span>
      </span>
      {!item.exists && item.source !== "sql" && <AlertTriangle size={13} className="text-warn" />}
      {edited && <span className="size-2 rounded-full bg-[var(--edit-border)]" title="Edited" />}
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
        <h2 className="type-title mr-2">{input.name}</h2>
        {edit && <Chip status="edited">edited</Chip>}
        {input.format && <Chip>{input.format}</Chip>}
        {info?.kinds.map((k) => <Chip key={k}>{k.replace(/_/g, " ")}</Chip>)}
        {info?.units.map((u) => <Chip key={u}>{u.replace(/_/g, " ")}</Chip>)}
        <div className="type-caption w-full truncate font-mono font-normal text-text-3" title={input.path ?? ""}>
          {input.source} · {input.path}
        </div>
        {info && info.columns.length > 0 && <div className="type-caption w-full font-normal text-text-2">Read as columns: {info.columns.join(", ")}</div>}
      </div>
      {table.isLoading ? (
        <Spinner />
      ) : table.error || !table.data ? (
        <div className="p-4">
          <Notice tone="error">{(table.error as Error | null)?.message ?? "Cannot read the table"}</Notice>
        </div>
      ) : !table.data.editable ? (
        <div className="p-4">
          <Notice tone="warn">This table has {table.data.total.toLocaleString()} rows: too large to edit here. Replace its file in the workspace instead.</Notice>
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
