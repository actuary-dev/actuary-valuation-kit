import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { post, request, useCatalog, useHealth, useJob } from "@/api/client";
import type { Job, Workspace } from "@/api/types";
import { Button, Dialog, Field, Input, NumberInput, Notice, Select, Spinner, Toggle } from "@/components/ui";
import { basisLabel, productLabel } from "@/lib/labels";
import { active } from "@/lib/status";
import { useStudio } from "@/store/studio";

export function LinkDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [folder, setFolder] = useState("");
  const [name, setName] = useState("");
  const client = useQueryClient();
  const { setWorkspace } = useStudio();
  const link = useMutation({
    mutationFn: () => post<Workspace>("/api/workspaces", { folder, name }),
    onSuccess: (item) => {
      client.invalidateQueries({ queryKey: ["workspaces"] });
      setWorkspace(item.id);
      onClose();
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title="Link a folder"
      description="A folder on this computer that holds run files (JSON or YAML) and the inputs they name. Nothing in it is changed."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!folder} busy={link.isPending} onClick={() => link.mutate()}>
            Link
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="Folder">
          <Input value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="C:\\valuations\\2025-Q4" autoFocus />
        </Field>
        <Field label="Name" hint="Defaults to the folder name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        {link.error && <Notice tone="error">{(link.error as Error).message}</Notice>}
      </div>
    </Dialog>
  );
}

export function DemoDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const health = useHealth();
  const catalog = useCatalog();
  const [product, setProduct] = useState("TERM");
  const [count, setCount] = useState<number | null>(200);
  const [seed, setSeed] = useState<number | null>(209);
  const [features, setFeatures] = useState(false);
  const [name, setName] = useState("");
  const client = useQueryClient();
  const { setWorkspace } = useStudio();
  // idle -> asking -> generating -> idle, with the new workspace open; a refusal, a failed or a
  // stopped job, or a job the studio no longer knows leads to `failed`, where it can be repeated.
  const [state, setState] = useState<{ is: "idle" } | { is: "asking" } | { is: "generating"; job: string } | { is: "failed"; why: string }>({ is: "idle" });
  const job = state.is === "generating" ? state.job : null;
  const progress = useJob(job);
  const working = state.is === "asking" || state.is === "generating";
  const start = () => {
    setState({ is: "asking" });
    post<Job>("/api/workspaces/demo", { product, count: count ?? 200, seed: seed ?? 209, features: product === "UNIT_LINKED" && features, name })
      .then((made) => setState({ is: "generating", job: made.id }), (error: Error) => setState({ is: "failed", why: error.message }));
  };
  const made = useRef<string | null>(null); // the job whose book is already open
  const { data, error } = progress;
  useEffect(() => {
    if (!job || made.current === job) return;
    if (error && !data) return setState({ is: "failed", why: "The studio no longer knows this job. Generate the book again." });
    if (data?.id !== job || active(data.status)) return;
    if (data.status !== "completed") return setState({ is: "failed", why: data.message || "The book was not generated." });
    made.current = job;
    const folder = (data.result as { folder?: string } | undefined)?.folder;
    client.fetchQuery({ queryKey: ["workspaces"], staleTime: 0, queryFn: () => request<{ workspaces: Workspace[] }>("/api/workspaces") }).then((list) => {
      const book = list.workspaces.find((w) => w.folder === folder);
      if (book) setWorkspace(book.id);
      setState({ is: "idle" });
      onClose();
    }, (reason: Error) => setState({ is: "failed", why: `The book was generated, but the list of workspaces could not be read: ${reason.message}` }));
  }, [job, data, error, client, setWorkspace, onClose]);
  const info = catalog.data?.[product];
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => !o && !working && onClose()}
      title="New demo book"
      description="An invented book with a complete basis and every run file (valuation, cases, capital, IFRS 17 measurement and roll-forward where the product supports them). The data is invented for demonstration and is not a market calibration."
      footer={
        <>
          <Button onClick={onClose} disabled={working}>
            Cancel
          </Button>
          <Button variant="primary" busy={working} disabled={!count || count < 1} onClick={start}>
            Generate
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="Product" className="col-span-2">
          <Select value={product} onChange={setProduct} options={(health.data?.demo_products ?? ["TERM"]).map((p): [string, string] => [p, productLabel(p)])} />
        </Field>
        {info && (
          <div className="type-small col-span-2 text-text-2">
            {info.family === "rider" ? "Rider" : info.family === "savings" ? "Savings product" : "Protection product"} · {info.measurement_model} · {info.bases.map(basisLabel).join(", ")} · {info.parameters.length} parameters · {info.tables.length} tables
          </div>
        )}
        <Field label="Policies">
          <NumberInput value={count} onChange={setCount} min={1} step={1} />
        </Field>
        <Field label="Seed">
          <NumberInput value={seed} onChange={setSeed} step={1} />
        </Field>
        <Field label="Name" className="col-span-2" hint="Defaults to the product name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        {product === "UNIT_LINKED" && (
          <div className="col-span-2">
            <Toggle checked={features} onChange={setFeatures} label="Funding, settlement and pension variants" />
          </div>
        )}
        {working && <div className="col-span-2 -mx-4"><Spinner label="Generating the book. This takes a few seconds." /></div>}
        {state.is === "failed" && (
          <Notice tone="error" className="col-span-2">
            <div role="alert">{state.why}</div>
          </Notice>
        )}
      </div>
    </Dialog>
  );
}
