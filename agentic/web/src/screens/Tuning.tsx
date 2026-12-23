import { ChevronRight, Copy } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useApiQuery } from "@/api/provider";
import type { TuningItem } from "@/api/types";
import { Button, Empty, ErrorMessage, Field, PageTitle, Panel, Table, Waiting } from "@/components/ui";
import { filterTuning, tuningValue } from "@/lib/tuning";
import { TryChange } from "./TryChange";
import "./tuning.css";

function Source({ item }: { item: TuningItem }) {
  const [result, setResult] = useState<{ status: "copied" | "manual" }>();
  const fallback = useRef<HTMLInputElement>(null);
  const status = result?.status;
  useEffect(() => {
    if (result?.status === "manual") {
      fallback.current?.focus();
      fallback.current?.select();
    }
  }, [result]);
  async function copyPath() {
    const policy = (document as Document & { featurePolicy?: { allowsFeature: (name: string) => boolean } }).featurePolicy;
    if (navigator.clipboard && (policy?.allowsFeature("clipboard-write") ?? window === window.top)) {
      try {
        await navigator.clipboard.writeText(item.source);
        setResult({ status: "copied" });
        return;
      } catch {
        // The host can restrict clipboard access even when the API is present.
      }
    }
    setResult({ status: "manual" });
  }
  return <div className="tuning-source">
    <code>{item.source}</code>
    <Button tone="ghost" aria-label={`Copy path for ${item.name}`} onClick={() => void copyPath()}>
      <Copy size={14} aria-hidden="true" />Copy path
    </Button>
    <span role="status">{status === "copied" ? "Path copied." : status === "manual" ? "Select and copy the path below." : ""}</span>
    {status === "manual" && <input readOnly className="input mono" aria-label={`Path for ${item.name}`}
      value={item.source} ref={fallback} />}
  </div>;
}

export function Tuning() {
  const inventory = useApiQuery(["tuning"], (api) => api.tuning());
  const [query, setQuery] = useState("");
  const groups = filterTuning(inventory.data?.groups ?? [], query);
  const searching = Boolean(query.trim());
  return <div className="page tuning">
    <PageTitle title="Tuning">Inspect the agent layer’s current settings and where to change them.</PageTitle>
    <TryChange />
    <Field label="Search tuning settings"><input className="input" type="search" placeholder="Model, prompt, limit…"
      value={query} onChange={(event) => setQuery(event.target.value)} /></Field>
    <ErrorMessage error={inventory.error} />
    {inventory.isPending && <Waiting>Loading tuning settings…</Waiting>}
    {inventory.isSuccess && !groups.length && <Empty title="No matching settings" />}
    <div className="stack">
      {groups.map((group) => <Panel key={group.name}>
        <details key={searching ? "search" : "browse"} open={searching || group.name === "Models"}>
          <summary className="tuning-summary">
            <ChevronRight size={18} aria-hidden="true" />
            <h2>{group.name}</h2>
          </summary>
          <Table label={group.name}>
            <thead><tr>
              <th scope="col">Setting</th><th scope="col">Value</th>
              <th scope="col">Where to change it</th><th scope="col">Affects</th>
            </tr></thead>
            <tbody>{group.items.map((item) => <tr key={item.name}>
              <th scope="row" className="wrap-cell">{item.name}</th>
              <td className="wrap-cell tuning-value"><code>{tuningValue(item.value)}</code></td>
              <td className="wrap-cell"><Source item={item} /></td>
              <td className="wrap-cell">{item.affects}<span className="run-id">Plan §{item.plan_section}</span></td>
            </tr>)}</tbody>
          </Table>
        </details>
      </Panel>)}
    </div>
  </div>;
}
