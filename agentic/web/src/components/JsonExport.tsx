import { Copy, Download } from "lucide-react";
import { useState } from "react";
import { downloadJson } from "@/lib/format";
import { Button } from "./ui";

/** Export a recorded answer or evidence item in the console (plan §8.6). */
export function JsonExport({ filename, label, value, disabled }: {
  filename: string; label: string; value: () => unknown; disabled?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [manual, setManual] = useState<{ text: string } | null>(null);
  if (import.meta.env.MODE !== "showcase") {
    return <Button disabled={disabled} onClick={() => downloadJson(filename, value())}><Download size={15} />Export {label}</Button>;
  }

  async function copy() {
    const text = JSON.stringify(value(), null, 2) + "\n";
    const policy = (document as Document & { featurePolicy?: { allowsFeature: (name: string) => boolean } }).featurePolicy;
    if (navigator.clipboard && (policy?.allowsFeature("clipboard-write") ?? window === window.top)) {
      try {
        await navigator.clipboard.writeText(text);
        setManual(null);
        setCopied(true);
        return;
      } catch {
        // Some hosts allow scripts in the frame but restrict clipboard access.
      }
    }
    setCopied(false);
    setManual({ text });
  }

  return <div className="stack">
    <div><Button disabled={disabled} onClick={() => void copy()}><Copy size={15} />Copy {label}</Button></div>
    <p role="status">{copied ? "Copied to clipboard." : manual ? "Select and copy the JSON below." : ""}</p>
    {manual && <textarea aria-label={`${label} to copy`} className="input mono" readOnly rows={6} value={manual.text}
      ref={(field) => { if (field) { field.focus(); field.select(); } }} />}
  </div>;
}
