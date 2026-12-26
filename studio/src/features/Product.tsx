import { useQuery } from "@tanstack/react-query";
import { BookOpen, RotateCcw, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { useInputTable } from "@/api/client";
import { onboarding, type PolicyField } from "@/api/onboarding";
import type { ProductInfo } from "@/api/types";
import { PivotEditor } from "@/components/PivotEditor";
import { Card, Chip, Empty, Input, NumberInput, Notice, PageHeader, Segmented, Spinner, Unread } from "@/components/ui";
import { useRunSetup } from "@/hooks/useRunSetup";
import { cn, exact, fmtNumber } from "@/lib/format";
import { basisLabel, columnLabel, componentLabel, productLabel, prose, readable, tableLabel, variableHint } from "@/lib/labels";
import { distinctValues } from "./ImportColumns";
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
  const [tab, setTab] = useState<"parameters" | "features" | "columns" | "outputs">("parameters");
  if (!s.catalog) return <Spinner label="Loading the products" />;
  const products = s.productInfo;
  if (!products.length) return <Notice tone="warn">This run file names no product that this version of AVK knows. Choose another run file at the top.</Notice>;
  const product = products.find((p) => p.code === code) ?? products[0];
  const features = product.tables.filter((t) => t.fields.length);
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Product"
        subtitle="The parameters and features the formulas read. A change applies to the next run and is recorded with it; nothing has to be rebuilt."
        actions={products.length > 1 ? <Segmented label="Product" value={product.code} onChange={setCode} options={products.map((p): [string, string] => [p.code, productLabel(p.code)])} /> : undefined}
      />
      <ProductHeader product={product} />
      <Segmented
        label="Product view"
        value={tab}
        onChange={setTab}
        options={[
          ["parameters", `Parameters (${product.parameters.length})`],
          ["features", `Features (${features.length})`],
          ["columns", "Policy columns"],
          ["outputs", `Output dictionary (${product.outputs.length})`],
        ]}
      />
      {tab === "parameters" && <Parameters product={product} />}
      {tab === "features" && <Features product={product} />}
      {tab === "columns" && <PolicyColumns product={product} />}
      {tab === "outputs" && <Outputs product={product} />}
    </div>
  );
}

function ProductHeader({ product }: { product: ProductInfo }) {
  const facts: [string, string][] = [
    ["Family", product.family === "rider" ? "Rider" : product.family === "savings" ? "Savings" : "Protection"],
    ["Measurement model", { GMM: "General model (GMM)", VFA: "Variable fee approach (VFA)" }[product.measurement_model] ?? product.measurement_model],
    ["Bases", product.bases.map(basisLabel).join(", ")],
    ["Policy tables", [product.policy_table, ...product.companion_tables].map(tableLabel).join(", ")],
    ["Shocks", product.supported_shocks.map(readable).join(", ")],
    ["Tables read", String(product.tables.length)],
  ];
  return (
    <dl className="grid grid-cols-2 gap-x-5 gap-y-3 rounded-xl border border-border bg-surface p-4 sm:grid-cols-3 @7xl/main:grid-cols-6">
      {facts.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="type-caption text-text-2">{k}</dt>
          <dd className="font-medium">
            {v}
          </dd>
        </div>
      ))}
    </dl>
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
  if (!table.data && !table.error) return <Spinner label="Loading the parameters" />;
  const editedTable = !!s.draft.tables.product_parameters;
  const shown = rows.filter((r) => (!query || `${r.name} ${readable(r.name)}`.toLowerCase().includes(query.trim().toLowerCase())) && (!onlyChanged || r.name in edits));
  const groups = Array.from(new Set(shown.map((r) => r.group))).sort((a, b) => (a === "Other" ? 1 : b === "Other" ? -1 : a.localeCompare(b)));
  return (
    <div className="flex flex-col gap-4">
      {table.error && <Unread what="The stored parameters" error={table.error} retry={table.refetch} busy={table.isFetching} />}
      {editedTable && <Notice tone="warn">The table of product parameters is also edited under Assumptions. The values here are applied on top of it.</Notice>}
      <div className="flex items-center gap-3">
        <div className="relative w-72">
          <Search size={14} className="absolute top-[11px] left-2.5 text-text-3" aria-hidden="true" />
          <Input className="pl-8" placeholder="Find a parameter" aria-label="Find a parameter" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <label className="type-small flex items-center gap-2">
          <input type="checkbox" checked={onlyChanged} onChange={(e) => setOnlyChanged(e.target.checked)} /> Only what I changed ({Object.keys(edits).length})
        </label>
      </div>
      {!shown.length && !table.error && <Notice>{query ? `No parameter matches “${query}”.` : "No parameter is changed."}</Notice>}
      <div className="grid grid-cols-1 items-start gap-4 @7xl/main:grid-cols-2">
        {groups.map((group) => (
          <Card key={group} title={group} padded={false}>
            <table className="grid-table w-full">
              <thead>
                <tr>
                  <th>Parameter</th>
                  <th className="num">Stored</th>
                  <th className="num w-28 @3xl/main:w-44">Value for this run</th>
                  <th className="w-8" aria-label="Back to the stored value" />
                </tr>
              </thead>
              <tbody>
                {shown
                  .filter((r) => r.group === group)
                  .map((r) => {
                    const edited = r.name in edits;
                    return (
                      <tr key={r.name}>
                        <td className="whitespace-normal">
                          <div className="flex flex-wrap items-center gap-x-2">
                            <span className={cn("font-medium", !r.used && "text-text-2")} title={variableHint(r.name)}>{readable(r.name)}</span>
                            {!r.used && <Chip>Not read by the formulas</Chip>}
                            {r.stored === null && <Chip>Default {fmtNumber(r.fallback)}</Chip>}
                          </div>
                        </td>
                        <td className="num text-text-2" title={exact(r.stored)}>
                          {r.stored === null ? "Not stored" : fmtNumber(r.stored)}
                        </td>
                        <td className="py-1">
                          <NumberInput label={`${readable(r.name)} for this run`} className="h-8" edited={edited} value={edited ? edits[r.name] : (r.stored ?? r.fallback)} onChange={(v) => s.setParameter(column, r.name, v, r.stored)} />
                        </td>
                        <td>
                          {edited && (
                            <button className="rounded p-1 text-warn hover:bg-surface-2" title="Back to the stored value" aria-label={`Back to the stored ${readable(r.name)}`} onClick={() => s.setParameter(column, r.name, null, r.stored)}>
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
        <Empty icon={<BookOpen size={30} />} title="No feature tables">
          The design of {productLabel(product.code)} is in its parameters and assumption tables. Change those instead.
        </Empty>
      </Card>
    );
  const active = tables.find((t) => t.name === name) ?? tables[0];
  return (
    <div className="grid grid-cols-1 gap-4 @3xl/main:grid-cols-[240px_minmax(0,1fr)]">
      <div className="grid content-start gap-1 sm:grid-cols-2 @3xl/main:grid-cols-1">
        {tables.map((t) => (
          <button key={t.name} onClick={() => setName(t.name)} className={cn("rounded-md px-3 py-2 text-left hover:bg-surface-2", t.name === active.name && "bg-accent-soft text-accent-text")}>
            <div className="font-medium" title={variableHint(t.name)}>{tableLabel(t.name)}</div>
            <div className="type-caption font-normal text-text-2">{t.fields.length} {t.fields.length === 1 ? "field" : "fields"}</div>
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
  if (!table.data) return table.error ? <Unread what="This table" error={table.error} retry={table.refetch} busy={table.isFetching} /> : <Spinner label="Loading the table" />;
  const edit = s.draft.tables[name];
  return (
    <Card title={tableLabel(name)} subtitle="Each row is a field, each column a variant, fund or key. A value outside the rule of its field turns red." padded={false}>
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

/** What a column holds, from the same list that Import policies asks for. */
function holds(field: PolicyField) {
  const values = distinctValues(field.values).map(([key, told]) => (key === told ? key : `${key} (${told})`));
  const kinds: Record<string, string> = { amount: "Money", rate: "Fraction or percent", years: "Years", months: "Months", count: "Whole number", quantity: "Number", date: "Date" };
  return [values.join(", ") || (kinds[field.kind] ?? "Text"), field.note].filter(Boolean).join(". ");
}

export function PolicyColumns({ product }: { product: ProductInfo }) {
  const listed = useQuery({ queryKey: ["import-products"], queryFn: onboarding.products, retry: false });
  if (listed.error) return <Unread what="The policy columns" error={listed.error} retry={listed.refetch} busy={listed.isFetching} />;
  if (!listed.data) return <Spinner label="Loading the policy columns" />;
  const found = listed.data.products.find((item) => item.product === product.code);
  if (!found) return <Notice tone="warn">The policy columns of this product cannot be listed.</Notice>;
  return (
    <Card title="Policy columns" subtitle="What each policy needs. Import policies matches the columns of your own file to these." padded={false}>
      <div className="scroll-thin max-h-[65vh] overflow-auto" tabIndex={0} role="region" aria-label="Policy columns">
        <table className="grid-table w-full">
          <thead>
            <tr>
              <th>Column</th>
              <th>Needed</th>
              <th>Meaning</th>
              <th>Unit or values</th>
            </tr>
          </thead>
          <tbody>
            {found.fields.map((field) => (
              <tr key={field.name}>
                <td className="align-top">
                  <span className="font-medium">{field.name}</span>
                  {field.own && <span className="type-caption block text-text-2">Added by this product</span>}
                </td>
                <td className="align-top">{field.required ? "Yes" : "No"}</td>
                <td className="max-w-[34rem] min-w-64 align-top whitespace-normal text-text-2">{field.meaning}</td>
                <td className="min-w-48 align-top whitespace-normal text-text-2">{holds(field)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Outputs({ product }: { product: ProductInfo }) {
  const [query, setQuery] = useState("");
  const shown = product.outputs.filter((o) => !query || `${o.name} ${columnLabel(o.name)} ${o.definition} ${componentLabel(o.component)} ${o.source}`.toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <Card title="Output dictionary" subtitle="What each output column is. Hover for its variable and where its formula is written." padded={false}>
      <div className="border-b border-border px-3 py-2">
        <div className="relative w-72">
          <Search size={14} className="absolute top-[9px] left-2.5 text-text-3" aria-hidden="true" />
          <Input className="h-8 pl-8" placeholder="Find an output" aria-label="Find an output" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      </div>
      <div className="scroll-thin max-h-[65vh] overflow-auto" tabIndex={0} role="region" aria-label="Output dictionary">
        <table className="grid-table w-full">
          <thead>
            <tr>
              <th>Output</th>
              <th>Definition</th>
              <th>Component</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((o) => (
              <tr key={o.name}>
                <td className="align-top">
                  <span className="font-medium" title={variableHint(o.name)}>{columnLabel(o.name)}</span>
                </td>
                <td className="max-w-[34rem] min-w-64 align-top whitespace-normal text-text-2">{prose(o.definition) || "Not documented"}</td>
                <td className="align-top" title={`${variableHint(o.source)}\nFormula in ${o.location}`}>{componentLabel(o.component)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!shown.length && <p className="type-small px-4 py-6 text-center text-text-2">No output matches “{query}”.</p>}
      </div>
    </Card>
  );
}
