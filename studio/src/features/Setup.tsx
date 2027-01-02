import { ChevronDown, ChevronRight, Plus, RotateCcw, Trash2 } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { AnalysisFile } from "@/components/AnalysisFile";
import { JsonEditor } from "@/components/JsonEditor";
import { Button, Card, Chip, Field, InfoTip, Input, NumberInput, Notice, PageHeader, Segmented, Select, Toggle } from "@/components/ui";
import { useCapabilities } from "@/api/client";
import { useRunSetup } from "@/hooks/useRunSetup";
import { blocks } from "@/lib/reserveSettings";
import { ReserveCard, updateBlock } from "./ReserveCard";
import { unsupportedRunTypes } from "@/lib/capabilities";
import { cn, fmtDate, runTypeLabel } from "@/lib/format";
import { basisLabel, productLabel, readable, tableLabel, variableHint } from "@/lib/labels";
import { navigate } from "@/shell/router";
import { NeedRunFile } from "@/shell/Shell";

type Obj = Record<string, unknown>;
const RUN_TYPES = ["Valuation", "Sensitivities", "StressCapital", "IFRS17", "TechnicalProvisions", ...Object.keys(blocks)].map((t): [string, string] => [t, runTypeLabel(t)]);
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function Reset({ edited, onReset }: { edited: boolean; onReset: () => void }) {
  if (!edited) return null;
  return (
    <button className="type-caption inline-flex items-center gap-1 text-warn hover:underline" onClick={onReset} title="Back to the run file's value">
      <RotateCcw size={11} /> reset
    </button>
  );
}

/** The measurement model in words; its initials are the usual name of the setting. */
const modelLabel = (model: string) => ({ GMM: "General model", VFA: "Variable fee approach", PAA: "Premium allocation approach" })[model] ?? model;

function Labelled({ label, edited, onReset, hint, children, className }: { label: string; edited: boolean; onReset: () => void; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-col gap-1", className)}>
      <div className="flex items-center gap-2">
        <span className="type-caption text-text-2">{label}</span>
        {hint && <InfoTip>{hint}</InfoTip>}
        <span className="ml-auto">
          <Reset edited={edited} onReset={onReset} />
        </span>
      </div>
      {children}
    </div>
  );
}

export function SetupScreen() {
  return (
    <NeedRunFile>
      <SetupBody />
    </NeedRunFile>
  );
}

function SetupBody() {
  const s = useRunSetup();
  const runType = s.value<string>("Run_Type");
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Run setup" subtitle={`Starting from ${s.runFile}. What you change is highlighted, and the run file itself stays as it is.`} />
      <div className="grid grid-cols-1 items-start gap-5 @5xl/main:grid-cols-2">
        <RunCard />
        <div className="flex flex-col gap-5">
          <ProductsCard />
          <ScopeCard />
        </div>
      </div>
      {(runType === "Valuation" || runType === "Sensitivities") && <CasesCard />}
      {(runType === "StressCapital" || (runType === "IFRS17" && (s.value<Obj>("IFRS17") ?? {}).RA_Method === "cost_of_capital")) && <StressCard />}
      {runType === "IFRS17" && <Ifrs17Card />}
      {runType === "Valuation" && <ScenarioCard />}
      {runType === "Valuation" && s.products.includes("UNIT_LINKED") && <DynamicLapseCard />}
      {blocks[runType] ? <ReserveCard key={runType} type={runType} /> : <AdvancedCard />}
    </div>
  );
}

function RunCard() {
  const s = useRunSetup();
  const capabilities = useCapabilities();
  const runType = s.value<string>("Run_Type");
  const unsupported = unsupportedRunTypes(capabilities.data?.capabilities ?? [], s.products);
  const chooseType = (type: string) => {
    if (type === runType) return;
    if (blocks[type] || blocks[runType]) {
      // A run file can declare only the block for its own type.
      const exclusive: Record<string, string> = { ...blocks, TechnicalProvisions: "Technical_Provisions" };
      if (exclusive[runType]) s.setValue(exclusive[runType], undefined);
      if (exclusive[type]) s.resetValue(exclusive[type]);
      for (const key of ["Cases", "Scenario_Summary", "Output_Request", "Dynamic_Lapse"]) {
        if (type === s.raw.Run_Type) s.resetValue(key);
        else if (blocks[type] && s.value(key) != null && !(key === "Dynamic_Lapse" && type === "SolvencyII")) s.setValue(key, undefined);
      }
    }
    s.setValue("Run_Type", type);
  };
  // Technical provisions need a block of settings that this screen does not write.
  if (!s.value("Technical_Provisions") && !s.raw.Technical_Provisions) unsupported.TechnicalProvisions ??= "choose a run file made for them on Books.";
  const reasons = Object.entries(unsupported).filter(([type]) => type !== runType);
  const device = s.value<string>("Device") ?? "cpu";
  const field = (key: string) => ({ edited: s.isEdited(key), onReset: () => s.resetValue(key) });
  return (
    <Card title="Run" subtitle="What is valued, when and how far">
      <div className="grid grid-cols-2 gap-4">
        <Field label="Run label" className="col-span-2" hint="Shown in results and comparisons">
          <Input value={s.draft.label} placeholder={`${runTypeLabel(s.value<string>("Run_Type"))} ${[s.products.map(productLabel).join(", "), fmtDate(s.value<string>("Valuation_Date") ?? "")].filter(Boolean).join(", ")}`} onChange={(e) => s.updateDraft((d) => ({ ...d, label: e.target.value }))} />
        </Field>
        <Labelled label="Run type" {...field("Run_Type")} onReset={() => chooseType(String(s.raw.Run_Type))} className="col-span-2" hint="Choose the calculation to run. The products you select determine which calculations are available.">
          <Segmented label="Run type" value={runType} onChange={chooseType} options={RUN_TYPES} disabled={unsupported} />
          {unsupported[runType] && <Notice tone="warn">{unsupported[runType]}</Notice>}
          <ul className="type-caption font-normal text-text-2">
            {[...new Set(reasons.map(([, why]) => why))].map((why) => (
              <li key={why}>
                {reasons.filter((r) => r[1] === why).map(([type]) => runTypeLabel(type)).join(", ")}: {why}
              </li>
            ))}
          </ul>
        </Labelled>
        <Labelled label="Valuation date" {...field("Valuation_Date")} hint="The results are reported at this date.">
          <Input type="date" aria-label="Valuation date" edited={s.isEdited("Valuation_Date")} value={normaliseDate(s.value<string>("Valuation_Date"))} onChange={(e) => s.setValue("Valuation_Date", e.target.value)} />
        </Labelled>
        <Labelled label="Fiscal year starts" {...field("fiscal_start_month")}>
          <Select edited={s.isEdited("fiscal_start_month")} value={String(s.value<number>("fiscal_start_month") ?? 1)} onChange={(v) => s.setValue("fiscal_start_month", Number(v))} options={MONTHS.map((m, i): [string, string] => [String(i + 1), m])} />
        </Labelled>
        <Labelled label="Projection term in years" {...field("Projection_Term")}>
          <NumberInput label="Projection term in years" edited={s.isEdited("Projection_Term")} value={s.value<number>("Projection_Term")} step={1} min={1} onChange={(v) => v !== null && s.setValue("Projection_Term", Math.max(1, Math.round(v)))} />
        </Labelled>
        <Labelled label="Policies in a batch" {...field("Batch_Size")} hint="How many policies are projected at once. The results do not depend on it.">
          <NumberInput label="Policies in a batch" edited={s.isEdited("Batch_Size")} value={s.value<number>("Batch_Size")} step={1024} min={1} onChange={(v) => v !== null && s.setValue("Batch_Size", Math.max(1, Math.round(v)))} />
        </Labelled>
        <Labelled label="Policy-month cashflows" {...field("Output_seriatim_cf_flag")} hint="Also writes every output column for every policy and month. The files are large for a big book.">
          <Toggle checked={s.value<number>("Output_seriatim_cf_flag") === 1} onChange={(v) => s.setValue("Output_seriatim_cf_flag", v ? 1 : 0)} label={s.value<number>("Output_seriatim_cf_flag") === 1 ? "Written" : "Not written"} />
        </Labelled>
        <Labelled label="Currency" {...field("Currency")} hint="Three letters, such as INR. Amounts are not converted. This says what they are in, so that two runs in different currencies are never subtracted. A currency column in the policy data must agree.">
          <Input
            aria-label="Currency"
            edited={s.isEdited("Currency")}
            value={s.value<string>("Currency") ?? ""}
            maxLength={3}
            placeholder="Not stated: reads as $"
            onChange={(e) => {
              const text = e.target.value.toUpperCase().replace(/[^A-Z]/g, "");
              s.setValue("Currency", text || undefined);
            }}
          />
        </Labelled>
        {device !== "cpu" && (
          <Labelled label="Device" {...field("Device")}>
            <Notice tone="warn">
              This release runs on the CPU only, so this run would stop.{" "}
              <button className="font-medium underline" onClick={() => s.setValue("Device", "cpu")}>
                Use the CPU
              </button>
            </Notice>
          </Labelled>
        )}
      </div>
    </Card>
  );
}

function normaliseDate(value: string | undefined): string {
  if (!value) return "";
  const match = /^(\d{2})-(\d{2})-(\d{4})$/.exec(value);
  return match ? `${match[3]}-${match[2]}-${match[1]}` : value;
}

function ProductsCard() {
  const s = useRunSetup();
  const inputs = new Set((s.description.data?.inputs ?? []).map((i) => i.name));
  // What this run can value comes first.
  const all = Object.values(s.catalog ?? {}).sort((a, b) => Number(inputs.has(b.policy_table)) - Number(inputs.has(a.policy_table)));
  const chosen = new Set(s.products);
  const selectProducts = (next: string[]) => {
    const type = s.value<string>("Run_Type");
    if (blocks[type]) updateBlock(s, type, next);
    s.setValue("Products_to_run", next);
  };
  const toggle = (code: string) => {
    const next = Object.keys(s.catalog ?? {}).filter((c) => (c === code ? !chosen.has(c) : chosen.has(c)));
    if (next.length) selectProducts(next);
  };
  const row = (p: (typeof all)[number]) => {
    const available = inputs.has(p.policy_table);
    return (
      <label key={p.code} className={cn("flex cursor-pointer items-start gap-2 rounded-lg border border-border p-2.5 has-disabled:cursor-not-allowed", chosen.has(p.code) && "border-accent bg-accent-soft/50", !available && "bg-surface-2")}>
        <input type="checkbox" className="mt-0.5" checked={chosen.has(p.code)} disabled={!available && !chosen.has(p.code)} onChange={() => toggle(p.code)} />
        <span className="min-w-0">
          <span className="block font-medium">{productLabel(p.code)}</span>
          <span className="type-caption block font-normal text-text-2">
            {[readable(p.family), modelLabel(p.measurement_model), p.bases.map(basisLabel).join(", ")].join(" · ")}
          </span>
          {!available && <span className="type-caption block font-normal text-text-2">Needs the table <span className="font-medium" title={variableHint(p.policy_table)}>{tableLabel(p.policy_table)}</span></span>}
        </span>
      </label>
    );
  };
  const usable = all.filter((p) => inputs.has(p.policy_table) || chosen.has(p.code));
  const rest = all.filter((p) => !usable.includes(p));
  return (
    <Card title="Products and riders" subtitle="What this run values">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {usable.map(row)}
      </div>
      {rest.length > 0 && <details className="mt-3">
        <summary>{rest.length} more products, which this book has no policies for</summary>
        <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">{rest.map(row)}</div>
      </details>}
      <Reset edited={s.isEdited("Products_to_run")} onReset={() => selectProducts(s.raw.Products_to_run as string[])} />
    </Card>
  );
}

function ScopeCard() {
  const s = useRunSetup();
  const count = s.draft.selected.length;
  return (
    <Card title="Policies" subtitle="Value the whole book, or only the policies you select">
      <div className="flex flex-col gap-3">
        <Segmented label="Policies to value" value={s.draft.scope} onChange={(scope) => s.updateDraft((d) => ({ ...d, scope }))} options={[["all", "Whole book"], ["selected", `Selected (${count})`]]} />
        {s.draft.scope === "selected" && !count && <Notice tone="warn">No policy is selected yet.</Notice>}
        <div className="type-small text-text-2">
          An audit workbook can take up to 50 of the selected policies.{" "}
          <button className="font-medium text-accent-text underline" onClick={() => navigate("policies")}>
            Choose policies
          </button>
        </div>
      </div>
    </Card>
  );
}

// Cases ------------------------------------------------------------------------------------

const SHOCK_FIELDS = ["Multiplicative", "Additive", "Start_Month", "End_Month"] as const;
const SHOCK_LABEL = { Multiplicative: "Multiply by", Additive: "Add", Start_Month: "First month", End_Month: "Last month" };
const validName = (name: string) => /^[A-Za-z0-9][A-Za-z0-9 _.-]*$/.test(name) && !/[ .]$/.test(name);

function CasesCard() {
  const s = useRunSetup();
  const cases = s.value<unknown>("Cases");
  const shocks = useMemo(() => {
    const set = new Set<string>();
    s.productInfo.forEach((p) => p.supported_shocks.forEach((x) => set.add(x)));
    return Array.from(set.size ? set : new Set(["mortality", "morbidity", "lapse", "expense", "inflation", "interest"])).sort();
  }, [s.productInfo]);
  if (cases && !Array.isArray(cases)) {
    const csv = (cases as Obj).CSV as string | undefined;
    return (
      <Card title="Cases" subtitle="Read from a case table">
        {csv ? <AnalysisFile path={csv} title="Case table" /> : <JsonEditor value={cases} onApply={(v) => s.setValue("Cases", v)} />}
      </Card>
    );
  }
  const list = (cases as Obj[] | undefined) ?? [];
  const set = (next: Obj[]) => s.setValue("Cases", next.length ? next : undefined);
  const required = s.value<string>("Run_Type") === "Sensitivities";
  return (
    <Card
      title="Sensitivity cases"
      subtitle="Each case shocks assumptions or replaces inputs around the base. First and last month are both included."
      actions={
        <>
          <Reset edited={s.isEdited("Cases")} onReset={() => s.resetValue("Cases")} />
          <Button size="sm" icon={<Plus size={13} />} onClick={() => set([...list, { Name: `case ${list.length + 1}`, Shocks: {} }])}>
            Add a case
          </Button>
        </>
      }
    >
      {required && !list.length && <Notice tone="warn">A sensitivities run needs at least one case.</Notice>}
      {!list.length && !required && <div className="type-small text-text-2">No cases, so the run values the base only.</div>}
      <div className="flex flex-col gap-3">
        {list.map((item, index) => (
          <CaseEditor
            key={index}
            item={item}
            shocks={shocks}
            onChange={(next) => set(list.map((c, i) => (i === index ? next : c)))}
            onDelete={() => set(list.filter((_, i) => i !== index))}
          />
        ))}
      </div>
    </Card>
  );
}

function CaseEditor({ item, shocks, onChange, onDelete }: { item: Obj; shocks: string[]; onChange: (item: Obj) => void; onDelete: () => void }) {
  const s = useRunSetup();
  const [open, setOpen] = useState(true);
  const [raw, setRaw] = useState(false);
  const shockMap = (item.Shocks as Record<string, Obj | Obj[]>) ?? {};
  const overrides = (item.Overrides as Obj) ?? {};
  const setShock = (risk: string, key: string, value: unknown) => {
    const current = shockMap[risk];
    const base = Array.isArray(current) ? current[0] ?? {} : current ?? {};
    const next: Obj = { ...base };
    if (value === null || value === "" || value === undefined) delete next[key];
    else next[key] = value;
    const all = { ...shockMap };
    if (Object.keys(next).length) all[risk] = next;
    else delete all[risk];
    onChange({ ...item, Shocks: all });
  };
  const setOverride = (key: string, value: unknown) => {
    const next = { ...overrides };
    if (value === undefined || value === null || (typeof value === "object" && !Object.keys(value as Obj).length)) delete next[key];
    else next[key] = value;
    const copy = { ...item };
    if (Object.keys(next).length) copy.Overrides = next;
    else delete copy.Overrides;
    onChange(copy);
  };
  const params = (overrides.Parameters as Record<string, Record<string, number>>) ?? {};
  return (
    <div className="rounded-lg border border-border">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <button onClick={() => setOpen(!open)} className="rounded p-1 text-text-2 hover:bg-surface-2" aria-expanded={open} aria-label={open ? "Hide this case" : "Show this case"}>
          {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
        </button>
        <Input aria-label="Name of the case" aria-invalid={!validName(String(item.Name ?? ""))} className={cn("h-8 w-64 font-medium", !validName(String(item.Name ?? "")) && "border-neg")} value={String(item.Name ?? "")} onChange={(e) => onChange({ ...item, Name: e.target.value })} />
        {!validName(String(item.Name ?? "")) && <span className="type-caption text-neg">Use letters, digits, spaces, _ . and -. The name is also that of the output folder.</span>}
        <span className="type-caption font-normal text-text-2">
          {Object.keys(shockMap).length} shock{Object.keys(shockMap).length === 1 ? "" : "s"}
          {Object.keys(overrides).length ? ` · replaces ${Object.keys(overrides).map(readable).join(", ").toLowerCase()}` : ""}
        </span>
        <div className="ml-auto flex gap-1">
          <Button size="sm" variant="ghost" onClick={() => setRaw(!raw)}>
            {raw ? "Edit as a form" : "Edit as JSON"}
          </Button>
          <Button size="sm" variant="ghost" icon={<Trash2 size={13} />} onClick={onDelete}>
            Remove
          </Button>
        </div>
      </div>
      {open && (
        <div className="border-t border-border p-3">
          {raw ? (
            <JsonEditor value={item} onApply={(v) => onChange(v as Obj)} rows={10} />
          ) : (
            <div className="flex flex-col gap-4">
              <div className="scroll-thin overflow-x-auto"><table className="grid-table w-full">
                <thead>
                  <tr>
                    <th>Risk</th>
                    {SHOCK_FIELDS.map((f) => (
                      <th key={f} className="num" title={f}>
                        {SHOCK_LABEL[f]}
                      </th>
                    ))}
                    {shocks.includes("lapse") && <th className="num" title="Maximum_Decrease">Largest fall</th>}
                  </tr>
                </thead>
                <tbody>
                  {shocks.map((risk) => {
                    const entry = shockMap[risk];
                    const shock = (Array.isArray(entry) ? entry[0] : entry) ?? {};
                    return (
                      <tr key={risk} className={cn(entry && "bg-accent-soft/40")}>
                        <td className="font-medium" title={variableHint(risk)}>
                          {readable(risk)}
                          {Array.isArray(entry) && entry.length > 1 && <Chip className="ml-2">{entry.length} periods, edit as JSON</Chip>}
                        </td>
                        {SHOCK_FIELDS.map((f) => (
                          <td key={f} className="py-1">
                            {f === "End_Month" ? (
                              <input className="cell-input" aria-label={`${readable(risk)}, ${SHOCK_LABEL[f].toLowerCase()}`} placeholder="last" value={shock[f] === undefined ? "" : String(shock[f])} onChange={(e) => setShock(risk, f, e.target.value === "" ? null : e.target.value === "last" ? "last" : Number(e.target.value))} />
                            ) : (
                              <input
                                className="cell-input"
                                aria-label={`${readable(risk)}, ${SHOCK_LABEL[f].toLowerCase()}`}
                                type="number"
                                step="any"
                                placeholder={f === "Multiplicative" ? "1" : f === "Additive" ? "0" : ""}
                                value={shock[f] === undefined ? "" : String(shock[f])}
                                onChange={(e) => setShock(risk, f, e.target.value === "" ? null : Number(e.target.value))}
                              />
                            )}
                          </td>
                        ))}
                        {shocks.includes("lapse") && <td className="py-1">
                          {risk === "lapse" && <input className="cell-input" aria-label="Lapse, largest fall" type="number" step="any" placeholder="1" value={shock.Maximum_Decrease === undefined ? "" : String(shock.Maximum_Decrease)} onChange={(e) => setShock(risk, "Maximum_Decrease", e.target.value === "" ? null : Number(e.target.value))} />}
                        </td>}
                      </tr>
                    );
                  })}
                </tbody>
              </table></div>
              <div className="grid grid-cols-2 gap-3 @3xl/main:grid-cols-3">
                <Field label="Mass lapse, as a fraction">
                  <NumberInput value={(item.Mass_Lapse as number) ?? null} onChange={(v) => { const c = { ...item }; if (v === null) delete c.Mass_Lapse; else c.Mass_Lapse = v; onChange(c); }} placeholder="None" />
                </Field>
                <Field label="Valuation date of this case">
                  <Input type="date" value={normaliseDate(overrides.Valuation_Date as string)} onChange={(e) => setOverride("Valuation_Date", e.target.value || undefined)} />
                </Field>
              </div>
              <div>
                <div className="type-caption mb-1.5 text-text-2">Product parameters of this case</div>
                <ParamOverrides products={s.productInfo.map((p) => ({ code: p.code, parameters: p.parameters }))} value={params} onChange={(v) => setOverride("Parameters", v)} />
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ParamOverrides({ products, value, onChange }: { products: { code: string; parameters: string[] }[]; value: Record<string, Record<string, number>>; onChange: (v: Record<string, Record<string, number>>) => void }) {
  const [product, setProduct] = useState(products[0]?.code ?? "");
  const [name, setName] = useState("");
  const params = products.find((p) => p.code === product)?.parameters ?? [];
  const entries = Object.entries(value).flatMap(([code, values]) => Object.entries(values).map(([n, v]) => ({ code, n, v })));
  const put = (code: string, n: string, v: number | null) => {
    const next = { ...value, [code]: { ...(value[code] ?? {}) } };
    if (v === null) delete next[code][n];
    else next[code][n] = v;
    if (!Object.keys(next[code]).length) delete next[code];
    onChange(next);
  };
  return (
    <div className="flex flex-col gap-2">
      {entries.map((e) => (
        <div key={`${e.code}.${e.n}`} className="grid grid-cols-[7rem_minmax(0,1fr)_9rem_auto] items-center gap-2">
          <span className="type-small text-text-2">{productLabel(e.code)}</span>
          <span className="min-w-0 truncate type-small font-medium" title={variableHint(e.n)}>{readable(e.n)}</span>
          <NumberInput label={readable(e.n)} value={e.v} onChange={(v) => put(e.code, e.n, v)} />
          <button className="rounded p-1 text-text-3 hover:text-neg" onClick={() => put(e.code, e.n, null)} aria-label={`Remove ${readable(e.n)}`}>
            <Trash2 size={13} />
          </button>
        </div>
      ))}
      <div className="flex items-center gap-2">
        <Select label="Product" className="w-40" value={product} onChange={setProduct} options={products.map((p): [string, string] => [p.code, productLabel(p.code)])} />
        <Select label="Parameter" className="min-w-0 flex-1" value={name} onChange={setName} options={[["", "Choose a parameter"], ...params.map((p): [string, string] => [p, readable(p)])]} />
        <Button size="sm" disabled={!name} onClick={() => { put(product, name, 0); setName(""); }}>
          Add
        </Button>
      </div>
    </div>
  );
}

// Stress capital ---------------------------------------------------------------------------

function StressCard() {
  const s = useRunSetup();
  const stress = s.value<unknown>("Stress_Set");
  if (stress === undefined || stress === null)
    return (
      <Card title="Stress set">
        <Notice tone="warn">This run type needs a stress set. Add one as JSON below.</Notice>
        <div className="mt-3">
          <JsonEditor value={{ Cases: [], Settings: { Aggregation: "portfolio", Cost_of_Capital_Rate: 0.06, Discount_Curve: "reference_forward" } }} onApply={(v) => s.setValue("Stress_Set", v)} label="Add stress set" />
        </div>
      </Card>
    );
  if (typeof stress === "string")
    return (
      <Card title="Stress set" subtitle="Read from a preset file">
        <div className="type-small font-mono text-text-2">{stress}</div>
        <div className="mt-3">
          <JsonEditor value={stress} onApply={(v) => s.setValue("Stress_Set", v)} rows={2} />
        </div>
      </Card>
    );
  const obj = stress as Obj;
  const settings = (obj.Settings as Obj) ?? {};
  const op = (settings.Operational_Risk as Obj) ?? {};
  const put = (key: string, value: unknown) => {
    const next = { ...settings };
    if (value === null || value === undefined || value === "") delete next[key];
    else next[key] = value;
    s.setValue("Stress_Set", { ...obj, Settings: next });
  };
  const cases = obj.Cases as Obj | Obj[] | undefined;
  const correlation = obj.Correlation as Obj | string | undefined;
  return (
    <Card title="Stress capital" subtitle="Stresses, their correlations and the capital settings" actions={<Reset edited={s.isEdited("Stress_Set")} onReset={() => s.resetValue("Stress_Set")} />}>
      <div className="grid grid-cols-2 gap-4 @3xl/main:grid-cols-3">
        <Field label="Aggregation">
          <Select value={String(settings.Aggregation ?? "portfolio")} onChange={(v) => put("Aggregation", v)} options={[["portfolio", "Portfolio"], ["policy", "Policy"]]} />
        </Field>
        <Field label="Cost of capital rate">
          <NumberInput value={settings.Cost_of_Capital_Rate as number} onChange={(v) => put("Cost_of_Capital_Rate", v)} />
        </Field>
        <Field label="Discount curve" hint="A scenario, or Table.Column">
          <Input value={String(settings.Discount_Curve ?? "")} onChange={(e) => put("Discount_Curve", e.target.value)} />
        </Field>
        <Field label="Diversification floor">
          <NumberInput value={(settings.Diversification_Floor as number) ?? null} placeholder="0, off" onChange={(v) => put("Diversification_Floor", v)} />
        </Field>
        <Field label="Cost loading">
          <NumberInput value={(settings.Cost_Loading as number) ?? null} placeholder="1" onChange={(v) => put("Cost_Loading", v)} />
        </Field>
        <Field label="Operational risk: charge on premium and on best estimate liability" className="col-span-full">
          <div className="flex max-w-md gap-2">
            <NumberInput label="Charge on premium" value={(op.Premium_Charge as number) ?? null} placeholder="None" onChange={(v) => put("Operational_Risk", clean({ ...op, Premium_Charge: v }))} />
            <NumberInput label="Charge on best estimate liability" value={(op.BEL_Charge as number) ?? null} placeholder="None" onChange={(v) => put("Operational_Risk", clean({ ...op, BEL_Charge: v }))} />
          </div>
        </Field>
      </div>
      <div className="mt-4 grid grid-cols-1 gap-4 @7xl/main:grid-cols-2">
        {cases && !Array.isArray(cases) && typeof cases.CSV === "string" ? <AnalysisFile path={cases.CSV} title="Stress cases" /> : <div><div className="type-caption mb-1 text-text-2">Stress cases, as JSON</div><JsonEditor value={cases ?? []} onApply={(v) => s.setValue("Stress_Set", { ...obj, Cases: v })} /></div>}
        {correlation && typeof correlation === "object" && typeof correlation.CSV === "string" ? <AnalysisFile path={correlation.CSV} title="Correlations" /> : typeof correlation === "string" && correlation.endsWith(".csv") ? <AnalysisFile path={correlation} title="Correlations" /> : <div><div className="type-caption mb-1 text-text-2">Correlations, as JSON</div><JsonEditor value={correlation ?? null} onApply={(v) => s.setValue("Stress_Set", { ...obj, Correlation: v })} /></div>}
      </div>
    </Card>
  );
}

const clean = (o: Obj) => {
  const r: Obj = {};
  Object.entries(o).forEach(([k, v]) => v !== null && v !== undefined && (r[k] = v));
  return Object.keys(r).length ? r : null;
};

// IFRS 17 ------------------------------------------------------------------------------------

function Ifrs17Card() {
  const s = useRunSetup();
  const block = (s.value<Obj>("IFRS17") ?? {}) as Obj;
  const put = (key: string, value: unknown) => {
    const next = { ...block };
    if (value === null || value === undefined || value === "") delete next[key];
    else next[key] = value;
    s.setValue("IFRS17", next);
  };
  const tables = (s.description.data?.inputs ?? []).map((i) => i.name);
  const policyTable = s.productInfo[0]?.policy_table;
  const roll = block.Roll_Forward as Obj | undefined;
  const opening = (roll?.Opening as Obj) ?? {};
  const vfa = s.productInfo.some((p) => p.measurement_model === "VFA");
  return (
    <Card title="IFRS 17" subtitle={vfa ? "Variable fee approach for unit-linked business, the general model for the rest" : "General measurement model by portfolio, cohort and profitability group"} actions={<Reset edited={s.isEdited("IFRS17")} onReset={() => s.resetValue("IFRS17")} />}>
      <div className="grid grid-cols-2 gap-4 @3xl/main:grid-cols-3">
        <Field label="Reporting months" hint="1 to 120">
          <NumberInput value={block.Reporting_Months as number} step={1} min={1} max={120} onChange={(v) => put("Reporting_Months", v === null ? null : Math.round(v))} />
        </Field>
        <Field label="Locked-in curves" hint="The table of curves by cohort">
          <Select value={String(block.Locked_In_Curves ?? "")} onChange={(v) => put("Locked_In_Curves", v)} options={[["", vfa ? "Not needed here" : "Choose a table"], ...tables.map((t): [string, string] => [t, tableLabel(t)])]} />
        </Field>
        <Field label="Current curve" hint="The name of a scenario or curve">
          <Input value={String(block.Current_Curve ?? "")} onChange={(e) => put("Current_Curve", e.target.value)} />
        </Field>
        <Field label="Profitability field" hint={`A column of ${policyTable ?? "the policy table"}`}>
          <Input value={String(block.Profitability_Field ?? "")} onChange={(e) => put("Profitability_Field", e.target.value)} />
        </Field>
        <Field label="Portfolio field" hint="Optional">
          <Input value={String(block.Portfolio_Field ?? "")} onChange={(e) => put("Portfolio_Field", e.target.value)} />
        </Field>
        <Field label="Cohort field" hint="Optional">
          <Input value={String(block.Cohort_Field ?? "")} onChange={(e) => put("Cohort_Field", e.target.value)} />
        </Field>
        <Field label="Risk adjustment method">
          <Select value={String(block.RA_Method ?? "ratio")} onChange={(v) => put("RA_Method", v)} options={[["ratio", "Ratio of claims"], ["cost_of_capital", "Cost of capital, needs a stress set"]]} />
        </Field>
        {block.RA_Method !== "cost_of_capital" && (
          <Field label="Risk adjustment ratio">
            <NumberInput value={block.RA_Ratio as number} onChange={(v) => put("RA_Ratio", v)} />
          </Field>
        )}
        <Field label="Risk adjustment ratio, reinsurance held" hint="With its sign">
          <NumberInput value={block.RI_RA_Ratio as number} onChange={(v) => put("RI_RA_Ratio", v)} />
        </Field>
      </div>
      <div className="mt-4 rounded-lg border border-border p-3">
        <Toggle checked={!!roll} onChange={(on) => put("Roll_Forward", on ? { Opening: { Valuation_Date: "", Policy_Data: {} }, Opening_Balances: "opening_balances" } : null)} label="Roll forward from opening balances" />
        {roll && (
          <div className="mt-3 grid grid-cols-2 gap-4 @3xl/main:grid-cols-3">
            <Field label="Opening valuation date">
              <Input type="date" value={normaliseDate(opening.Valuation_Date as string)} onChange={(e) => put("Roll_Forward", { ...roll, Opening: { ...opening, Valuation_Date: e.target.value } })} />
            </Field>
            <Field label="Opening balances table">
              <Select value={String(roll.Opening_Balances ?? "")} onChange={(v) => put("Roll_Forward", { ...roll, Opening_Balances: v })} options={tables.map((t): [string, string] => [t, tableLabel(t)])} />
            </Field>
            <div className="col-span-full">
              <div className="type-caption mb-1 text-text-2">Opening policy data: the file of each table</div>
              <JsonEditor value={opening.Policy_Data ?? {}} rows={4} onApply={(v) => put("Roll_Forward", { ...roll, Opening: { ...opening, Policy_Data: v } })} />
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}

// Stochastic -------------------------------------------------------------------------------

function ListInput({ value, onChange }: { value: number[]; onChange: (v: number[]) => void }) {
  const [text, setText] = useState(value.join(", "));
  // An empty place between commas is no number, not a zero.
  const numbers = () => text.split(",").map((x) => x.trim()).filter(Boolean).map(Number).filter(Number.isFinite);
  return <Input value={text} onChange={(e) => setText(e.target.value)} onBlur={() => { onChange(numbers()); setText(numbers().join(", ")); }} />;
}

function ScenarioCard() {
  const s = useRunSetup();
  const summary = s.value<Obj | null>("Scenario_Summary");
  const scenarios = s.description.data?.scenarios;
  return (
    <Card title="Economic scenarios" subtitle="Runs over many paths, with weighted statistics of every total" actions={<Reset edited={s.isEdited("Scenario_Summary")} onReset={() => s.resetValue("Scenario_Summary")} />}>
      <div className="type-small mb-3 text-text-2">
        Scenario source: {scenarios ? <span className="font-mono">{scenarios.path ?? scenarios.source}</span> : "none, so the run uses the curves of the interest-rate tables"}
      </div>
      <Toggle checked={!!summary} onChange={(on) => s.setValue("Scenario_Summary", on ? { Percentiles: [0.5, 0.95], CTE_Levels: [0.95], Tail: "upper" } : undefined)} label="Write a summary over the paths: percentiles and tail averages" />
      {summary && (
        <div className="mt-3 grid grid-cols-2 gap-4 @3xl/main:grid-cols-3">
          <Field label="Percentiles" hint="From 0 to 1, separated by commas">
            <ListInput value={(summary.Percentiles as number[]) ?? []} onChange={(v) => s.setValue("Scenario_Summary", { ...summary, Percentiles: v })} />
          </Field>
          <Field label="Tail average levels (CTE)" hint="From 0 to 1, separated by commas">
            <ListInput value={(summary.CTE_Levels as number[]) ?? []} onChange={(v) => s.setValue("Scenario_Summary", { ...summary, CTE_Levels: v })} />
          </Field>
          <Field label="Tail">
            <Select value={String(summary.Tail ?? "upper")} onChange={(v) => s.setValue("Scenario_Summary", { ...summary, Tail: v })} options={[["upper", "Upper"], ["lower", "Lower"]]} />
          </Field>
        </div>
      )}
    </Card>
  );
}

function DynamicLapseCard() {
  const s = useRunSetup();
  const block = s.value<Record<string, Obj> | null>("Dynamic_Lapse");
  const off = { Enabled: false, Slope: 0, Floor: 0, Cap: 1 };
  const bases = ["reserving", "be", "mc"];
  return (
    <Card title="Dynamic lapse for unit-linked business" subtitle="Lapses move with how far the fund is above or below its guarantee, between the floor and the cap" actions={<Reset edited={s.isEdited("Dynamic_Lapse")} onReset={() => s.resetValue("Dynamic_Lapse")} />}>
      <Toggle checked={!!block} onChange={(on) => s.setValue("Dynamic_Lapse", on ? { reserving: off, be: off, mc: { ...off, Enabled: true } } : undefined)} label="Set dynamic lapse" />
      {block && (
        <table className="grid-table mt-3 w-full">
          <thead>
            <tr>
              <th>Basis</th>
              <th>Enabled</th>
              <th className="num">Slope</th>
              <th className="num">Floor</th>
              <th className="num">Cap</th>
            </tr>
          </thead>
          <tbody>
            {bases.map((b) => {
              const row = block[b] ?? off;
              const put = (k: string, v: unknown) => s.setValue("Dynamic_Lapse", { ...block, [b]: { ...row, [k]: v } });
              return (
                <tr key={b}>
                  <td className="font-medium">{basisLabel(b)}</td>
                  <td>
                    <input type="checkbox" aria-label={`Dynamic lapse for ${basisLabel(b)}`} checked={!!row.Enabled} onChange={(e) => put("Enabled", e.target.checked)} />
                  </td>
                  {["Slope", "Floor", "Cap"].map((k) => (
                    <td key={k}>
                      <input className="cell-input" aria-label={`${k}, ${basisLabel(b)}`} type="number" step="any" value={String(row[k] ?? "")} onChange={(e) => put(k, Number(e.target.value))} />
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function AdvancedCard() {
  const s = useRunSetup();
  const [open, setOpen] = useState(false);
  const merged = { ...s.raw, ...Object.fromEntries(Object.entries(s.draft.settings).filter(([, v]) => v !== null)) };
  for (const [k, v] of Object.entries(s.draft.settings)) if (v === null) delete (merged as Obj)[k];
  delete (merged as Obj).Inputs;
  return (
    <Card title="All settings as JSON" subtitle="Every setting of the run file with your changes. The studio sets the inputs and the output folder of each run itself." actions={<Button size="sm" variant="ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"}</Button>}>
      {open ? (
        <JsonEditor
          value={merged}
          rows={18}
          onApply={(v) => {
            const next = v as Obj;
            for (const key of new Set([...Object.keys(merged), ...Object.keys(next)])) {
              if (key === "Inputs" || key === "Output_path") continue;
              s.setValue(key, key in next ? next[key] : undefined);
            }
          }}
        />
      ) : (
        <div className="type-small text-text-2">Change any setting directly, also those without a form above.</div>
      )}
    </Card>
  );
}
