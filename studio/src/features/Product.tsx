import { BookOpen, RotateCcw, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { useInputTable } from "@/api/client";
import type { ProductInfo } from "@/api/types";
import { PivotEditor } from "@/components/PivotEditor";
import { Card, Chip, Empty, Input, NumberInput, Notice, PageHeader, Segmented, Spinner } from "@/components/ui";
import { useRunSetup } from "@/hooks/useRunSetup";
import { cn, exact, fmtNumber, titleCase } from "@/lib/format";
import { NeedRunFile } from "@/shell/Shell";

const GROUPS: [string, RegExp][] = [
  ["IFRS 17", /ifrs|\bra\b|ra ratio/i],
  ["Prudence margins", /margin|prudent|setback|proportion/i],
  ["Reinsurance", /reins|retention/i],
  ["Capital and solvency", /capital|solvency|stress|risk|diversif|catastroph|mass lapse|cost of capital|operational/i],
  ["Expenses and inflation", /expense|inflation|commission|claim/i],
  ["Tax and profit", /tax|profit|transfer|shareholder/i],
  ["Bonus and policyholder", /bonus|surrender|paid.?up|gsv|ssv|take.?up|asset share|smoothing|guarantee/i],
  ["Charges and funds", /charge|fmc|fund|allocation|withdraw|loyalty|unit/i],
];
const groupOf = (name: string) => GROUPS.find(([, pattern]) => pattern.test(name))?.[0] ?? "Other";

export function ProductScreen() {
  return (
    <NeedRunFile>
      <ProductBody />
    </NeedRunFile>
  );
}

function ProductBody() {
  const s = useRunSetup();
  const [code, setCode] = useState<string | null>(null);
  const [tab, setTab] = useState<"parameters" | "features" | "outputs">("parameters");
  if (s.description.isLoading || !s.catalog) return <Spinner />;
  const products = s.productInfo;
  if (!products.length) return <Notice tone="warn">The run has no known product.</Notice>;
  const product = products.find((p) => p.code === code) ?? products[0];
  const features = product.tables.filter((t) => t.fields.length);
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Product"
        subtitle="Parameters and product features as the formulas read them. They are read at run time, not compiled into the kernel: a change needs no rebuild and is recorded with the run."
        actions={products.length > 1 ? <Segmented label="Product" value={product.code} onChange={setCode} options={products.map((p): [string, string] => [p.code, titleCase(p.code)])} /> : undefined}
      />
      <ProductHeader product={product} />
      <Segmented
        label="Product view"
        value={tab}
        onChange={setTab}
        options={[
          ["parameters", `Parameters (${product.parameters.length})`],
          ["features", `Features (${features.length})`],
          ["outputs", `Output dictionary (${product.outputs.length})`],
        ]}
      />
      {tab === "parameters" && <Parameters product={product} />}
      {tab === "features" && <Features product={product} />}
      {tab === "outputs" && <Outputs product={product} />}
    </div>
  );
}

function ProductHeader({ product }: { product: ProductInfo }) {
  const facts: [string, string][] = [
    ["Family", product.family === "rider" ? "Rider" : product.family === "savings" ? "Savings" : "Protection"],
    ["Measurement model", product.measurement_model],
    ["Bases", product.bases.join(", ")],
    ["Policy table", [product.policy_table, ...product.companion_tables].join(" + ")],
    ["Shocks", product.supported_shocks.join(", ")],
    ["Tables read", String(product.tables.length)],
  ];
  return (
    <div className="grid grid-cols-3 gap-3 rounded-xl border border-border bg-surface p-4 xl:grid-cols-6">
      {facts.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <div className="type-caption text-text-2">{k}</div>
          <div className="truncate font-medium" title={v}>
            {v}
          </div>
        </div>
      ))}
    </div>
  );
}

function Parameters({ product }: { product: ProductInfo }) {
  const s = useRunSetup();
  const table = useInputTable(s.workspace, s.runFile, "product_parameters", { limit: 20000 });
  const [query, setQuery] = useState("");
  const [onlyChanged, setOnlyChanged] = useState(false);
  const column = product.parameter_column;
  const edits = s.draft.parameters[column] ?? {};
  const rows = useMemo(() => {
    const stored = new Map<string, number>();
    const data = table.data;
    if (data) {
      const [p, n, v] = ["product", "parameter", "value"].map((c) => data.columns.indexOf(c));
      data.rows.forEach((row) => {
        if (row[p] === column) stored.set(String(row[n]), Number(row[v]));
      });
    }
    const names = new Set([...stored.keys(), ...product.parameters]);
    return Array.from(names)
      .sort((a, b) => a.localeCompare(b))
      .map((name) => ({
        name,
        stored: stored.has(name) ? stored.get(name)! : null,
        fallback: product.parameter_defaults[name] ?? null,
        used: product.parameters.includes(name),
        group: groupOf(name),
      }));
  }, [table.data, column, product]);
  if (table.isLoading) return <Spinner />;
  const editedTable = !!s.draft.tables.product_parameters;
  const shown = rows.filter((r) => (!query || r.name.toLowerCase().includes(query.toLowerCase())) && (!onlyChanged || r.name in edits));
  const groups = Array.from(new Set(shown.map((r) => r.group))).sort((a, b) => (a === "Other" ? 1 : b === "Other" ? -1 : a.localeCompare(b)));
  return (
    <div className="flex flex-col gap-4">
      {editedTable && <Notice tone="warn">The product_parameters table is also edited as a whole on Assumptions; values here are applied on top of it.</Notice>}
      <div className="flex items-center gap-3">
        <div className="relative w-80">
          <Search size={14} className="absolute top-2.5 left-2.5 text-text-3" />
          <Input className="pl-8" placeholder="Find a parameter" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <label className="type-small flex items-center gap-2">
          <input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} /> Changed only ({Object.keys(edits).length})
        </label>
      </div>
      <div className="grid grid-cols-1 gap-4 2xl:grid-cols-2">
        {groups.map((group) => (
          <Card key={group} title={group} padded={false}>
            <table className="grid-table w-full">
              <thead>
                <tr>
                  <th>Parameter</th>
                  <th className="num">Stored</th>
                  <th className="num w-44">Value for this run</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {shown
                  .filter((r) => r.group === group)
                  .map((r) => {
                    const edited = r.name in edits;
                    return (
                      <tr key={r.name}>
                        <td>
                          <div className="flex items-center gap-2">
                            <span className={cn("font-medium", !r.used && "text-text-3")}>{r.name}</span>
                            {!r.used && <Chip>not read by the formulas</Chip>}
                            {r.stored === null && <Chip>default {fmtNumber(r.fallback)}</Chip>}
                          </div>
                        </td>
                        <td className="num text-text-2" title={exact(r.stored)}>
                          {r.stored === null ? "–" : fmtNumber(r.stored)}
                        </td>
                        <td className="py-1">
                          <NumberInput className="h-8" edited={edited} value={edited ? edits[r.name] : (r.stored ?? r.fallback)} onChange={(v) => s.setParameter(column, r.name, v, r.stored)} />
                        </td>
                        <td>
                          {edited && (
                            <button className="text-warn" title="Back to stored" onClick={() => s.setParameter(column, r.name, null, r.stored)}>
                              <RotateCcw size={13} />
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </Card>
        ))}
      </div>
    </div>
  );
}

function Features({ product }: { product: ProductInfo }) {
  const tables = product.tables.filter((t) => t.fields.length);
  const [name, setName] = useState<string | null>(null);
  if (!tables.length)
    return (
      <Card>
        <Empty icon={<BookOpen size={30} />} title="No keyed feature tables">
          {titleCase(product.code)} keeps its design in parameters and assumption tables. Use Parameters and Assumptions.
        </Empty>
      </Card>
    );
  const active = tables.find((t) => t.name === name) ?? tables[0];
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
      <div className="flex flex-col gap-1">
        {tables.map((t) => (
          <button key={t.name} onClick={() => setName(t.name)} className={cn("rounded-md px-3 py-2 text-left hover:bg-surface-2", t.name === active.name && "bg-accent-soft text-accent-text")}>
            <div className="font-medium">{t.name}</div>
            <div className="type-caption font-normal text-text-2">{t.fields.length} fields</div>
          </button>
        ))}
      </div>
      <FeatureTable key={active.name} name={active.name} fields={active.fields} />
    </div>
  );
}

function FeatureTable({ name, fields }: { name: string; fields: ProductInfo["tables"][number]["fields"] }) {
  const s = useRunSetup();
  const table = useInputTable(s.workspace, s.runFile, name, { limit: 20000 });
  if (table.isLoading) return <Spinner />;
  if (!table.data) return <Notice tone="error">{(table.error as Error)?.message ?? "Cannot read the table"}</Notice>;
  const edit = s.draft.tables[name];
  return (
    <Card title={name} subtitle="Rows are fields with their rule; columns are variants, funds or keys. A value outside its rule turns red; the run's validation is the final check." padded={false}>
      <PivotEditor
        name={name}
        columns={edit?.columns ?? table.data.columns}
        dtypes={table.data.dtypes}
        base={table.data.rows}
        rows={edit?.rows ?? table.data.rows}
        defaultPivot={table.data.columns.includes("year") ? "field" : "key"}
        fields={fields}
        onChange={(rows, columns) => s.setTable(name, { columns: columns ?? edit?.columns ?? table.data!.columns, rows })}
        onReset={edit ? () => s.setTable(name, null) : undefined}
      />
    </Card>
  );
}

function Outputs({ product }: { product: ProductInfo }) {
  const [query, setQuery] = useState("");
  const shown = product.outputs.filter((o) => !query || `${o.name} ${o.definition} ${o.component}`.toLowerCase().includes(query.toLowerCase()));
  return (
    <Card title="Output dictionary" subtitle="Each output column, the formula column and basis it comes from, its component and its documented definition" padded={false}>
      <div className="border-b border-border px-3 py-2">
        <div className="relative w-80">
          <Search size={14} className="absolute top-2.5 left-2.5 text-text-3" />
          <Input className="h-8 pl-8" placeholder="Find an output" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      </div>
      <div className="scroll-thin max-h-[65vh] overflow-auto">
        <table className="grid-table w-full">
          <thead>
            <tr>
              <th>Output</th>
              <th>Formula column</th>
              <th>Basis</th>
              <th>Component</th>
              <th>Definition</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((o) => (
              <tr key={o.name}>
                <td className="font-mono text-[12px]">{o.name}</td>
                <td className="font-mono text-[12px]">{o.source}</td>
                <td>{o.basis ?? "–"}</td>
                <td>{o.component}</td>
                <td className="max-w-[36rem] truncate" title={o.definition}>
                  {o.definition || <span className="text-text-3">–</span>}
                </td>
                <td className="font-mono text-[11px] text-text-3">{o.location.split(/[\\/]/).slice(-2).join("/")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
