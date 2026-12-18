import { FileSpreadsheet, Filter, X } from "lucide-react";
import { useState } from "react";
import { matchingPolicies, useInputTable, usePolicySummary } from "@/api/client";
import type { PolicyIds } from "@/api/types";
import { DataGrid, initialGrid, type GridState } from "@/components/DataGrid";
import { Button, Chip, Notice, PageHeader, Segmented, Spinner, Stat } from "@/components/ui";
import { useRunSetup } from "@/hooks/useRunSetup";
import { fmtCompact } from "@/lib/format";
import { navigate } from "@/shell/router";
import { NeedRunFile } from "@/shell/Shell";

const AUDIT_LIMIT = 50;

export function PoliciesScreen() {
  return (
    <NeedRunFile>
      <PoliciesBody />
    </NeedRunFile>
  );
}

function PoliciesBody() {
  const s = useRunSetup();
  const tables = Array.from(new Set(s.productInfo.flatMap((p) => [p.policy_table, ...p.companion_tables, ...p.optional_companion_tables]))).filter((t) => s.description.data?.inputs.some((i) => i.name === t));
  const [tableName, setTableName] = useState<string | null>(null);
  const name = tableName && tables.includes(tableName) ? tableName : tables[0] ?? null;
  const [grid, setGrid] = useState<GridState>(initialGrid(100));
  const [filters, setFilters] = useState<[string, string][]>([]);
  const page = useInputTable(s.workspace, s.runFile, name, { ...grid, filters });
  const summary = usePolicySummary(s.workspace, s.runFile, name);
  const keyColumn = page.data?.identifier ?? undefined;
  const matches = page.data?.total ?? 0;
  const [picked, setPicked] = useState<PolicyIds | null>(null);
  const [picking, setPicking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const selected = new Set(s.draft.selected);

  const toggle = (key: string, rows?: string[]) =>
    s.updateDraft((d) => {
      const next = new Set(d.selected);
      for (const item of rows ?? [key]) {
        if (item.startsWith("-")) next.delete(item.slice(1));
        else if (rows) next.add(item);
        else if (next.has(item)) next.delete(item);
        else next.add(item);
      }
      return { ...d, selected: Array.from(next) };
    });

  // The server matches over the whole table: the rows on screen are only one page of it.
  const selectMatching = async (sample?: number) => {
    if (!name || !s.workspace || !s.runFile) return;
    setProblem(null);
    setPicking(true);
    try {
      const found = await matchingPolicies(s.workspace, s.runFile, name, { q: grid.q, filters }, sample);
      s.updateDraft((d) => ({ ...d, selected: Array.from(new Set([...d.selected, ...found.ids])) }));
      setPicked(found);
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setPicking(false);
    }
  };

  if (!name) return <Notice tone="warn">The run has no policy table.</Notice>;
  const categorical = (summary.data?.columns ?? []).filter((c) => c.values && c.distinct > 1 && c.distinct <= 25);
  const amount = (pattern: RegExp) => summary.data?.columns.find((c) => pattern.test(c.name) && c.total !== undefined);
  const sumAssured = amount(/^sum assured$/i);
  const premium = amount(/annualised premium|premium amount/i);

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Model points"
        subtitle="Browse the policy data the run reads. Select policies to value a subset, or to project them in the audit workbook (up to 50)."
        actions={tables.length > 1 ? <Segmented value={name} onChange={(v) => { setTableName(v); setGrid(initialGrid(100)); setFilters([]); }} options={tables.map((t): [string, string] => [t, t])} /> : undefined}
      />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Policies (rows)" value={summary.data?.rows.toLocaleString() ?? "…"} />
        <Stat label="Sum assured" value={fmtCompact(sumAssured?.total ?? null)} sub={sumAssured ? `${fmtCompact(sumAssured.minimum ?? null)} to ${fmtCompact(sumAssured.maximum ?? null)}` : undefined} />
        <Stat label="Annualised premium" value={fmtCompact(premium?.total ?? null)} sub={premium?.name} />
        <Stat label="Selected" value={s.draft.selected.length.toLocaleString()} sub={s.draft.scope === "selected" ? "the run values only these" : "the run values the whole book"} />
      </div>
      {categorical.length > 0 && (
        <div className="flex flex-wrap gap-4 rounded-xl border border-border bg-surface p-3">
          {categorical.slice(0, 8).map((c) => (
            <div key={c.name} className="min-w-40">
              <div className="type-caption mb-1 text-text-2">{c.name}</div>
              <div className="flex flex-wrap gap-1">
                {c.values!.slice(0, 8).map(([value, count]) => {
                  const on = filters.some(([fc, fv]) => fc === c.name && fv === value);
                  return (
                    <button
                      key={String(value)}
                      aria-pressed={on}
                      onClick={() => {
                        setGrid({ ...grid, offset: 0 });
                        setFilters(on ? filters.filter(([fc, fv]) => !(fc === c.name && fv === value)) : [...filters.filter(([fc]) => fc !== c.name), [c.name, String(value)]]);
                      }}
                      className={on ? "type-caption rounded-full bg-accent px-2 py-0.5 text-on-accent" : "type-caption rounded-full bg-surface-2 px-2 py-0.5 font-normal text-text-2 hover:bg-accent-soft"}
                    >
                      {value ?? "blank"} · {count}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-surface px-3 py-2">
        <span role="status" className="type-small font-medium">
          {selected.size.toLocaleString()} selected
          {picked?.sample && <span className="font-normal text-text-2"> · includes a sample of {picked.ids.length.toLocaleString()} from {picked.matched.toLocaleString()} matches</span>}
        </span>
        <Button size="sm" busy={picking} onClick={() => selectMatching()} disabled={!keyColumn || !matches}>
          Select every match ({matches.toLocaleString()})
        </Button>
        <Button size="sm" busy={picking} onClick={() => selectMatching(AUDIT_LIMIT)} disabled={!keyColumn || matches <= AUDIT_LIMIT} title="For an audit workbook: the first matches in file order, not a random sample">
          Select a sample of {AUDIT_LIMIT}
        </Button>
        <Button size="sm" variant="ghost" icon={<X size={13} />} disabled={!selected.size} onClick={() => { setPicked(null); s.updateDraft((d) => ({ ...d, selected: [] })); }}>
          Clear
        </Button>
        <span className="mx-2 h-5 w-px bg-border" />
        <Segmented value={s.draft.scope} onChange={(scope) => s.updateDraft((d) => ({ ...d, scope }))} options={[["all", "Run the whole book"], ["selected", "Run selected only"]]} />
        <Button size="sm" variant="primary" icon={<FileSpreadsheet size={13} />} className="ml-auto" disabled={!selected.size} onClick={() => navigate("audit")}>
          Audit workbook for the selection
        </Button>
        {selected.size > AUDIT_LIMIT && <Chip status="stopped">audit uses at most {AUDIT_LIMIT}</Chip>}
      </div>
      {problem && <Notice tone="error">{problem}</Notice>}
      {page.data && !keyColumn && <Notice tone="warn">{name} has no policy identifier column, so its rows cannot be selected.</Notice>}
      {filters.length > 0 && (
        <div className="flex items-center gap-2">
          <Filter size={14} className="text-text-3" />
          {filters.map(([c, v]) => (
            <Chip key={c}>
              {c} = {v}
              <button onClick={() => setFilters(filters.filter(([fc]) => fc !== c))} aria-label={`Remove filter ${c} = ${v}`}>
                <X size={11} />
              </button>
            </Chip>
          ))}
        </div>
      )}
      <div className="overflow-hidden rounded-xl border border-border bg-surface">
        {page.isLoading && !page.data ? (
          <Spinner />
        ) : (
          <DataGrid page={page.data} state={grid} onState={setGrid} loading={page.isFetching} selectable={!!keyColumn} selected={selected} onToggle={toggle} keyColumn={keyColumn} height="calc(100vh - 470px)" toolbar={<ColumnFilter columns={categorical.map((c) => c.name)} />} />
        )}
      </div>
    </div>
  );
}

function ColumnFilter({ columns }: { columns: string[] }) {
  if (!columns.length) return null;
  return <span className="type-caption font-normal text-text-3">Click a value above to filter</span>;
}
