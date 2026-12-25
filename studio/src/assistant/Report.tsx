import { useQuery } from "@tanstack/react-query";
import { Download, ExternalLink, Printer } from "lucide-react";
import { useRef } from "react";
import type { AnswerCard } from "@/api/assistant";
import { useWidth } from "@/components/LineChart";
import { Button, Skeleton, Unread } from "@/components/ui";
import { navigate } from "@/shell/router";

type Written = Extract<AnswerCard, { kind: "report" }>["data"];

/** A sheet of A4 as the report draws it, in the pixels of its own page. */
const SHEET = { width: 800, height: 1131 };
const link = "inline-flex h-8 items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 font-medium text-text no-underline hover:bg-surface-2";

/** A written report: its first page as it looks, and the ways to take it along. */
export function Report({ title, data }: { title: string; data: Written }) {
  const [box, width] = useWidth(380);
  const sheet = useRef<HTMLIFrameElement>(null);
  const page = useQuery({
    queryKey: ["report", data.url],
    staleTime: Infinity,
    queryFn: async () => {
      const response = await fetch(data.url);
      if (!response.ok) throw new Error("It is no longer kept here. Ask for it again.");
      return response.text();
    },
  });
  return (
    <>
      {data.summary && <p className="mb-3">{data.summary}</p>}
      {/* The height is kept from the start, so that nothing moves when the page arrives. */}
      <div ref={box} className="relative overflow-hidden rounded-md border border-border bg-white shadow-[var(--shadow-1)]" style={{ height: (width * SHEET.height) / SHEET.width }}>
        {page.data !== undefined && (
          <iframe
            ref={sheet}
            title={`Preview of ${title}`}
            // No scripts run in it. Same origin only lets this page start the printing.
            sandbox="allow-same-origin allow-modals"
            srcDoc={page.data}
            tabIndex={-1}
            scrolling="no"
            className="pointer-events-none origin-top-left border-0"
            style={{ ...SHEET, transform: `scale(${width / SHEET.width})` }}
          />
        )}
        {page.isPending && <Skeleton className="h-full" />}
        {page.error && <Unread what="The report" error={page.error} retry={page.refetch} busy={page.isFetching} />}
        {page.data !== undefined && <a href={data.url} target="_blank" rel="noreferrer" tabIndex={-1} aria-hidden="true" className="absolute inset-0" />}
      </div>
      {page.data !== undefined && (
        <div className="type-small mt-3 flex flex-wrap gap-2">
          <a className={link} href={data.url} target="_blank" rel="noreferrer"><ExternalLink size={14} aria-hidden="true" />Open</a>
          <Button size="sm" className="h-8" icon={<Printer size={14} />} onClick={() => sheet.current?.contentWindow?.print()}>Print</Button>
          <a className={link} href={data.download_url} download={data.file_name}><Download size={14} aria-hidden="true" />Download</a>
        </div>
      )}
      <p className="type-caption mt-2.5 font-normal text-text-2">
        {data.policies_named ? "It names policies, so think before you send it on." : "No policy numbers in it."}
        {data.worded_by_model && " The AI model worded the opening; the figures come from the runs."}
        {data.pack_id && <> <button className="font-medium text-accent-text hover:underline" onClick={() => navigate("packs")}>The review pack behind it</button></>}
      </p>
    </>
  );
}
