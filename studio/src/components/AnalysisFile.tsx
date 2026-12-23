import { FileSpreadsheet } from "lucide-react";
import { useAnalysisFile } from "@/api/client";
import { useRunSetup } from "@/hooks/useRunSetup";
import { TableEditor } from "./TableEditor";
import { Spinner, StatusChip, Unread } from "./ui";

/** A CSV the run file names directly (stress cases, correlations, case lists), editable;
 * the run uses an edited copy and the original stays untouched. */
export function AnalysisFile({ path, title, height = "40vh" }: { path: string; title: string; height?: string }) {
  const { workspace, draft, setFile } = useRunSetup();
  const base = useAnalysisFile(workspace, path);
  if (!base.data) return base.error ? <Unread what={path} error={base.error} retry={base.refetch} busy={base.isFetching} /> : <Spinner label={`Reading ${path}`} />;
  const key = base.data.path ?? path;
  const edit = draft.files[key];
  return (
    <div className="overflow-hidden rounded-lg border border-border">
      <div className="flex items-center gap-2 border-b border-border bg-surface-2 px-3 py-2">
        <FileSpreadsheet size={15} className="shrink-0 text-accent" aria-hidden="true" />
        <span className="type-small font-semibold">{title}</span>
        <span className="identifier min-w-0 truncate" title={key}>
          {key}
        </span>
        {edit && <StatusChip status="edited" />}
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
