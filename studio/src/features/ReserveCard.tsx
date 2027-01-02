import { useEffect, useRef } from "react";
import { useRunScope } from "@/api/scopes";
import { Card, Input, Notice, NumberInput, Select, Toggle } from "@/components/ui";
import { useRunSetup } from "@/hooks/useRunSetup";
import { runTypeLabel } from "@/lib/format";
import { productLabel } from "@/lib/labels";
import { blocks, HEALTH_RIDERS, read, rows, settingText, type Row, type Settings } from "@/lib/reserveSettings";
import { useSaved } from "@/store/studio";

function write(data: Settings, path: string, value: unknown) {
  const keys = path.split(".");
  const last = keys.pop()!;
  let parent = data;
  for (const key of keys) parent = (parent[key] ??= {}) as Settings;
  if (value == null || value === "") delete parent[last];
  else parent[last] = value;
}

/** Remove settings which no longer apply, including amounts for a product taken out. */
export function updateBlock(s: ReturnType<typeof useRunSetup>, type: string, products: string[], path?: string, value?: unknown) {
  const block = blocks[type];
  const data = s.value<Settings>(block);
  if (!data && !path) return;
  const next = structuredClone(data ?? {});
  const date = s.value<string>("Valuation_Date") ?? "";
  if (path) write(next, path, value);
  const { more } = rows(type, data ?? {}, s.products, s.madeFrom(s.products), date);
  if (!path) {
    for (const [key, , kind] of more) {
      const current = read(next, key);
      if (kind === "products" && Array.isArray(current)) {
        const kept = current.filter(code => products.includes(code));
        write(next, key, kept.length ? kept : null);
      }
      if (kind === "amounts" && current) {
        for (const code of Object.keys(current)) if (!products.includes(code)) write(next, `${key}.${code}`, null);
      }
    }
  }
  const visible = new Set(rows(type, next, products, s.madeFrom(products), date).more.map(([key]) => key));
  for (const [key, , kind] of more) {
    if (read(next, key) != null && !visible.has(key)) write(next, key, null);
    if (kind === "amounts" && !Object.keys(next[key] ?? {}).length) delete next[key];
  }
  if (next.Curve && !Object.keys(next.Curve).length) delete next.Curve;
  s.setValue(block, Object.keys(next).length ? next : undefined);
}

export function ReserveCard({ type }: { type: string }) {
  const s = useRunSetup();
  const scope = useRunScope(s.workspace, s.runFile).data?.scope;
  const saved = useSaved();
  const error = saved?.state === "saved" && scope?.state === "failed" && !scope.stale.length ? settingText(scope.error) : "";
  const optional = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (error && optional.current) optional.current.open = true;
  }, [error]);
  const block = blocks[type];
  const data = s.value<Settings>(block) ?? {};
  const date = s.value<string>("Valuation_Date") ?? "";
  const { products } = s;
  const { first, more, modern } = rows(type, data, products, s.madeFrom(products), date);
  const files = s.description.data?.setting_files ?? [];
  const change = (path: string, value: unknown) => updateBlock(s, type, products, path, value);

  const field = ([path, name, kind, help]: Row) => {
    const value = read(data, path);
    const edited = JSON.stringify(value) !== JSON.stringify(read((s.raw[block] ?? {}) as Settings, path));
    const put = (v: unknown) => change(path, v);
    const money = kind === "money" || kind === "amounts";
    const label = money ? `${name} (${data.Currency || s.value("Currency") || "run currency"})` : name;
    const choices = products.filter(code => path === "Single_Scenario_Products" ? s.madeFrom([code])[0] === "US_INCOME_ANNUITY"
      : path.endsWith("Annuities_Open_To_Revision") ? ["IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY"].includes(s.madeFrom([code])[0])
      : path.endsWith("Health.Products") ? HEALTH_RIDERS.includes(s.madeFrom([code])[0]) : true);
    if (kind === "products" && !choices.length) return null;
    function control() {
      switch (kind) {
        case "flag": case "group":
          return <Toggle label={label} checked={!!value} onChange={on => put(on ? kind === "group" ? {} : true : null)} />;
        case "products": {
          const selected = (value ?? []) as string[];
          return choices.map(code => <Toggle key={code} label={productLabel(code)} checked={selected.includes(code)} onChange={on => {
            const list = on ? [...selected, code] : selected.filter(c => c !== code);
            put(list.length ? list : null);
          }} />);
        }
        case "amounts":
          return products.map(code => <label key={code} className="type-small">{productLabel(code)}
            <NumberInput label={`${name}, ${productLabel(code)}`} value={(value as Settings)?.[code] as number} edited={edited} onChange={v => change(`${path}.${code}`, v)} />
          </label>);
        case "run": case "csv": case "curve": case "paths": {
          const match = kind === "run" ? /\.ya?ml$|\.json$/i : kind === "curve" ? /\.(csv|xlsx)$/i : kind === "paths" ? /\.parquet$/i : /\.csv$/i;
          const paths = files.filter(f => match.test(f));
          if (value && !paths.includes(String(value))) paths.unshift(String(value));
          return <Select label={label} edited={edited} value={String(value ?? "")} onChange={put} options={[["", paths.length ? "Choose a file" : "No matching files"], ...paths]} />;
        }
        case "rules":
          return <Select label={label} edited={edited} value={String(value ?? "")} onChange={put} options={[["", "Use the valuation date"], ["before_2027", "Up to 29 January 2027"], ["from_2027", "From 30 January 2027"]]} />;
        case "adjustment":
          return <Toggle label={label} checked={!!value} onChange={on => put(on ? modern ? {} : "published" : null)} />;
        case "date": case "text": case "currency":
          return <Input aria-label={label} edited={edited} type={kind === "date" ? "date" : "text"} value={String(value ?? "")}
            onChange={e => put(kind === "currency" ? e.target.value.toUpperCase().replace(/[^A-Z]/g, "").slice(0, 3) : e.target.value)} />;
        default:
          return <NumberInput label={label} edited={edited} value={value as number} onChange={put} />;
      }
    }
    const section = kind === "group" || kind === "adjustment"; // its own fields follow under a line
    return <div key={path} className={`flex min-w-0 flex-col gap-1 ${section ? "col-span-full border-t border-border pt-4" : ""}`} role="group" aria-label={name}>
      {!(["group", "flag", "adjustment"].includes(kind)) && <span className="type-caption text-text-2">{label}</span>}
      {control()}
      <p className="type-caption font-normal text-text-2">{help}</p>
    </div>;
  };
  const grid = "grid grid-cols-1 gap-4 sm:grid-cols-2 @5xl/main:grid-cols-3";
  return <Card title={runTypeLabel(type)} subtitle="Enter rates and shares as decimals. Choose files beside the run file or one folder below it."
    actions={s.isEdited(block) && <button className="type-caption text-warn hover:underline" onClick={() => s.resetValue(block)}>reset</button>}>
    {error && <Notice tone="error"><p role="alert" className="mb-3 break-words whitespace-pre-wrap">{error}</p></Notice>}
    <div className={grid}>{first.map(field)}</div>
    {type === "USAnnuityReserves" && <p className="type-small mt-3">Use a valuation date from 2026. For contracts issued in 2026–28, give the first principle-based issue date below.</p>}
    {type === "SolvencyII" && <p className="type-small mt-3">For reinsurance, give the default probability below. For a risk margin, supply yearly capital or calculate capital.</p>}
    <details ref={optional} className="mt-4">
      <summary>Optional settings</summary>
      {!!data.Volatility_Adjustment && modern !== (typeof data.Volatility_Adjustment === "object") &&
        <Notice tone="warn">The rules changed. Switch the volatility adjustment off and back on to use the selected rules.</Notice>}
      <div className={`mt-3 ${grid}`}>{more.map(field)}</div>
    </details>
  </Card>;
}
