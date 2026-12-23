import { useEffect, useState } from "react";
import { cn } from "@/lib/format";
import { Button } from "./ui";

/** Edit a JSON value as text; applies only when it parses. */
export function JsonEditor({ value, onApply, rows = 12, label = "Apply" }: { value: unknown; onApply: (value: unknown) => void; rows?: number; label?: string }) {
  const original = JSON.stringify(value ?? null, null, 2);
  const [text, setText] = useState(original);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setText(original), [original]);
  return (
    <div className="flex flex-col gap-2">
      <textarea
        value={text}
        rows={rows}
        spellCheck={false}
        aria-label="JSON"
        aria-invalid={!!error}
        onChange={(e) => {
          setText(e.target.value);
          try {
            JSON.parse(e.target.value);
            setError(null);
          } catch (err) {
            setError((err as Error).message);
          }
        }}
        className={cn("w-full rounded-md border border-border bg-surface-2 p-3 font-mono text-[12px] leading-5 focus:border-accent focus:shadow-[0_0_0_3px_var(--focus)] focus:outline-none", error && "border-neg")}
      />
      <div className="flex items-center gap-2">
        {error ? <span role="alert" className="type-caption text-neg">Not valid JSON. {error}</span> : <span className="type-caption font-normal text-text-2">{text === original ? "Nothing changed" : "Valid JSON, not applied yet"}</span>}
        <Button size="sm" className="ml-auto" disabled={!!error || text === original} onClick={() => onApply(JSON.parse(text))}>
          {label}
        </Button>
      </div>
    </div>
  );
}
