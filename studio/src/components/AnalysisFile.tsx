import { FileSpreadsheet } from "lucide-react";
import { useAnalysisFile } from "@/api/client";
import { useRunSetup } from "@/hooks/useRunSetup";
import { TableEditor } from "./TableEditor";
import { Chip, Notice, Spinner } from "./ui";

/** A CSV the run file names directly (stress cases, correlations, case lists), editable;
 * the run uses an edited copy and the original stays untouched. */
export function AnalysisFile({ path, title, height = "40vh" }: { path: string; title: string; height?: string }) {
  const { workspace, draft, setFile } = useRunSetup();
  const base = useAnalysisFile(workspace, path);
  if (base.isLoading) return <Spinner />;
  if (base.error || !base.data) return <Notice tone="warn">Cannot read {path}: {(base.error as Error | null)?.message}</Notice>;
  const key = base.data.path ?? path;
  const edit = draft.files[key];
  return (
    <div className="overflow-hidden rounded-lg border border-border">
      <div className="flex items-center gap-2 border-b border-border bg-surface-2 px-3 py-2">
        <FileSpreadsheet size={15} className="text-accent" />
        <span className="type-small font-semibold">{title}</span>
        <span className="type-caption truncate font-mono font-normal text-text-3" title={key}>
          {key}
        </span>
        {edit && <Chip status="edited">edited copy</Chip>}
      </div>
      <TableEditor
        name={title}
        columns={edit?.columns ?? base.data.columns}
        dtypes={base.data.dtypes}
        base={base.data.rows}
        rows={edit?.rows ?? base.data.rows}
        height={height}
        onChange={(rows, columns) => setFile(key, { columns: columns ?? edit?.columns ?? base.data!.columns, rows })}
        onReset={edit ? () => setFile(key, null) : undefined}
      />
    </div>
  );
}
