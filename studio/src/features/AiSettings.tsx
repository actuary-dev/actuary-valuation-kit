import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, Laptop, Cloud, MessageSquareText, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { forgetProvider, saveProvider, testProvider, useAssistantStatus, useProviders, type Provider } from "@/api/assistant";
import { confirmed } from "@/components/confirm";
import { Button, Card, Chip, Field, Input, Notice, PageHeader, Select, Spinner, Unread } from "@/components/ui";
import { cn } from "@/lib/format";
import { useAssistant } from "@/store/assistant";

const local = (p: Provider) => p.kind === "local";
/** The part of an address that a saved key belongs to. */
const site = (address: string | null) => /^https?:\/\/([^/?#\s]+)/i.exec((address ?? "").trim())?.[0].toLowerCase() ?? "";
const free = (p: Provider) => local(p) || p.models.some((m) => m.free);

/** Free and local ones first, as nobody should need a card to try it. */
export function groups(providers: Provider[]) {
  return [
    { title: "On this computer", detail: "Free. Nothing you ask leaves this computer. The model has to be installed first.", items: providers.filter(local) },
    { title: "Free to start", detail: "An online service with at least one free model. You need a key from its site.", items: providers.filter((p) => !local(p) && free(p)) },
    { title: "Paid by use", detail: "An online service that bills your own account with it. You need a key from its site.", items: providers.filter((p) => !free(p) && p.models.length > 0) },
    { title: "Any other service", detail: "For a service or a company gateway that is not listed. You need its address.", items: providers.filter((p) => !local(p) && !p.models.length) },
  ].filter((g) => g.items.length);
}

export function AiSettingsScreen() {
  const status = useAssistantStatus();
  const providers = useProviders(!!status);
  const [chosen, setChosen] = useState<string | null>(null);
  const list = providers.data ?? [];
  const active = list.find((p) => p.id === status?.provider?.id);
  const open = list.find((p) => p.id === chosen) ?? active ?? null;
  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="AI settings" subtitle="The assistant answers with the model you choose here. The figures always come from your runs, never from the model." />
      {status === undefined ? <Spinner label="Asking whether the assistant is here" /> : status === null ? <HowToSwitchOn /> : (
        <>
          <div className={cn("flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3", status.provider ? "border-pos/30 bg-pos-soft" : "border-border bg-surface")} role="status">
            {status.provider ? <Check size={18} className="text-pos" aria-hidden="true" /> : <MessageSquareText size={18} className="text-text-2" aria-hidden="true" />}
            <p className="min-w-60 flex-1">
              {status.provider ? <><strong className="font-semibold">{status.provider.model}</strong> from {status.provider.label} answers your questions.</> : <><strong className="font-semibold">No model is connected.</strong> Plain requests such as “compare the last two runs” still work. Connect a model to talk freely.</>}
            </p>
            <Button size="sm" onClick={() => useAssistant.getState().show()}>Ask something</Button>
          </div>
          {providers.isPending && <Spinner label="Loading the choices" />}
          {providers.error && !providers.data && <Unread what="The list of models" error={providers.error} retry={providers.refetch} busy={providers.isFetching} />}
          {list.length > 0 && (
            <div className="grid grid-cols-1 items-start gap-5 @3xl/main:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
              <div className="flex flex-col gap-5">
                {groups(list).map((g) => (
                  <section key={g.title}>
                    <h2 className="type-subhead">{g.title}</h2>
                    <p className="type-small mb-2 text-text-2">{g.detail}</p>
                    <ul className="grid grid-cols-1 gap-2">
                      {g.items.map((p) => (
                        <li key={p.id}>
                          <button
                            aria-pressed={open?.id === p.id}
                            onClick={() => {
                              setChosen(p.id);
                              requestAnimationFrame(() => document.getElementById("connect")?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
                            }}
                            className={cn("flex w-full items-center gap-3 rounded-xl border bg-surface px-3.5 py-3 text-left shadow-[var(--shadow-1)] hover:border-accent/60", open?.id === p.id ? "border-accent ring-1 ring-accent" : "border-border")}
                          >
                            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent">{local(p) ? <Laptop size={17} aria-hidden="true" /> : <Cloud size={17} aria-hidden="true" />}</span>
                            <span className="min-w-0 flex-1">
                              <span className="block truncate font-semibold">{p.label}</span>
                              <span className="type-caption block truncate font-normal text-text-2">{p.models.length ? p.models.slice(0, 3).map((m) => m.label).join(", ") + (p.models.length > 3 ? ` and ${p.models.length - 3} more` : "") : local(p) ? "Not found running" : "Any address that speaks the OpenAI format"}</span>
                            </span>
                            {p.id === active?.id ? <Chip tone="ok"><Check size={12} aria-hidden="true" /> In use</Chip> : p.configured && <Chip>Connected</Chip>}
                          </button>
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
              <div id="connect" className="@3xl/main:sticky @3xl/main:top-0">
                {open ? <Connect key={open.id} provider={open} current={open.id === active?.id ? status.provider?.model ?? "" : ""} /> : <Card title="Which one to choose"><p className="text-text-2">If you are not sure, take a free one. You can change it at any time.</p></Card>}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Connect({ provider: p, current }: { provider: Provider; current: string }) {
  const client = useQueryClient();
  const known = p.models.find((m) => m.id === current || m.label === current)?.id;
  const [model, setModel] = useState(known ?? p.models.find((m) => m.tools && m.free)?.id ?? p.models[0]?.id ?? "");
  const [key, setKey] = useState("");
  const [address, setAddress] = useState(p.base_url ?? "");
  const addressed = p.kind !== "anthropic";
  const own = p.id === "custom" || p.id === "azure"; // no address and no models but the person's own
  const name = p.id === "custom" ? "another address" : p.label;
  const moved = !!p.base_url && site(address) !== site(p.base_url);
  const kept = !moved && (p.key_saved ?? (p.needs_key && p.configured)); // a key is held for this address
  const keyed = p.needs_key || p.id === "custom";
  const picked = p.models.find((m) => m.id === model);
  const again = () => client.invalidateQueries({ queryKey: ["assistant"] });
  const save = useMutation({
    mutationFn: async () => {
      await saveProvider(p.id, { model, ...(addressed && address.trim() !== (p.base_url ?? "") ? { base_url: address.trim() } : {}), ...(key.trim() ? { api_key: key.trim() } : {}) });
      setKey(""); // it is with the assistant now; the page does not keep it
      return testProvider(p.id);
    },
    onSettled: again,
  });
  const forget = useMutation({ mutationFn: () => forgetProvider(p.id), onSuccess: async () => {
    save.reset();
    setKey("");
    await again();
    const now = client.getQueryData<Provider[]>(["assistant", "providers"])?.find((x) => x.id === p.id);
    setAddress(now?.base_url ?? ""); // back to its own address and model, or to none
    setModel(now?.models[0]?.id ?? "");
  } });
  const askForget = async () => {
    if (await confirmed({ title: `Remove ${name}?`, body: "Its key and address are deleted from this computer. The key itself stays valid until you delete it on the provider's site.", action: "Remove", danger: true })) forget.mutate();
  };
  const problem = save.error ?? forget.error;
  const ready = !!model.trim() && (!p.needs_key || kept || !!key.trim()) && (p.kind !== "openai_compatible" || !!address.trim());
  return (
    <Card title={`Connect ${name}`} actions={p.help_url && <a href={p.help_url} target="_blank" rel="noreferrer" className="type-small inline-flex items-center gap-1 font-medium text-accent-text hover:underline">{p.needs_key ? "Get a key" : "Its site"} <ExternalLink size={13} aria-hidden="true" /></a>}>
      <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); if (ready && !save.isPending) save.mutate(); }}>
        {addressed && own && (
          <Field label="Address" hint="It usually ends in /v1"><Input type="url" value={address} spellCheck={false} placeholder="https://example.com/v1" onChange={(e) => setAddress(e.target.value)} /></Field>
        )}
        {keyed && (
          <Field label={kept ? "New key" : "Key"} hint={<span aria-live="polite">{[
            kept ? "A key is saved for this address. Leave this empty to keep it."
              : moved ? `This is a new address. Paste its key${p.needs_key ? "" : ", or leave this empty if it needs none"}.`
              : p.needs_key ? "Paste the key from the provider's site. It is stored on this computer and is never shown again."
              : "No key is saved. Leave this empty if the service needs none. A key is stored on this computer and is never shown again.",
            "A key is only used for the address it was saved for.",
          ].join(" ")}</span>}>
            <Input type="password" value={key} autoComplete="off" spellCheck={false} placeholder={kept ? "••••••••••••" : ""} onChange={(e) => setKey(e.target.value)} />
          </Field>
        )}
        {p.models.length > (own ? 1 : 0) && !moved ? (
          <Field label="Model" hint={picked && !picked.tools ? "This model cannot use tools, so its answers are slower and simpler." : undefined}>
            <Select value={model} onChange={setModel} options={[...p.models].sort((a, b) => Number(b.free) - Number(a.free)).map((m): [string, string] => [m.id, `${m.label}${m.free && !local(p) ? " · free" : ""}`])} />
          </Field>
        ) : (
          <Field label="Model" hint={local(p) && !moved ? "Nothing answered on this computer. Start the program, then reload this page, or type the model's name." : "The name the service uses for the model"}>
            <Input value={model} spellCheck={false} onChange={(e) => setModel(e.target.value)} />
          </Field>
        )}
        {addressed && !own && (
          <details>
            <summary className="type-small">Another address</summary>
            <Field label="Address" className="mt-2" hint={moved && keyed && !key.trim() ? "Paste the key for this address above." : undefined}><Input type="url" value={address} spellCheck={false} onChange={(e) => setAddress(e.target.value)} /></Field>
          </details>
        )}
        <div className="type-small flex gap-2.5 rounded-lg bg-surface-2 px-3 py-2.5 text-text-2">
          <ShieldCheck size={16} className="mt-0.5 shrink-0 text-accent" aria-hidden="true" />
          {local(p) ? <p><strong className="font-semibold text-text">Nothing leaves this computer</strong> while the address above is one of its own.</p>
            : <p><strong className="font-semibold text-text">What leaves this computer:</strong> your questions, and whatever the assistant reads to answer them. That can include results, assumptions and single policies. It goes to {p.id === "custom" ? "the address above" : p.label} under your own agreement with them. For data that must stay here, use a model on this computer.</p>}
        </div>
        <div aria-live="polite">
          {problem && <Notice tone="error">{problem.message}</Notice>}
          {save.data && <Notice tone={save.data.ok ? "ok" : "error"}>{save.data.message}{save.data.ok && save.data.latency_ms ? ` It took ${(save.data.latency_ms / 1000).toFixed(1)} s.` : ""}</Notice>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" disabled={!ready} busy={save.isPending}>{save.isPending ? "Testing" : "Save and test"}</Button>
          {p.configured && <Button type="button" variant="ghost" busy={forget.isPending} onClick={() => void askForget()}>Remove</Button>}
        </div>
      </form>
    </Card>
  );
}

function HowToSwitchOn() {
  return (
    <Card title="Switch on the assistant">
      <p className="max-w-2xl text-text-2">The studio is running on its own. The assistant comes with the agent service, which opens this same studio with the assistant in it. Your books and runs stay where they are.</p>
      <ol className="mt-3 list-decimal space-y-1.5 pl-5">
        <li>Close the window where you started the studio.</li>
        <li>Start it with <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[13px]">avk-agents serve</code> instead.</li>
        <li>Open the link it shows, then come back to this page to choose a model. Some are free, and some run on this computer.</li>
      </ol>
    </Card>
  );
}
