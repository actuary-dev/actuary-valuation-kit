import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Fingerprint, Play, RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";
import { create } from "zustand";
import { approveScope, freezeScope, runScope, scopeKey, short, usable, useRunScope, type RunScope, type ScopeBody } from "@/api/scopes";
import { Button, Chip, Dialog, Field, Input, Notice, Spinner } from "@/components/ui";
import { fmtNumber, fmtSeconds, fmtTime, runTypeLabel, titleCase } from "@/lib/format";
import { navigate } from "@/shell/router";
import { useConnection } from "@/store/connection";
import { saveAll } from "@/store/drafts";
import { toSetup, useDraft, useSaved, useStudio } from "@/store/studio";

/** Whether the review of the run being set up is open; any screen may open it. */
export const useReview = create<{ open: boolean; by: string; show: () => void; hide: () => void; setBy: (by: string) => void }>()((set) => ({
  open: false,
  by: "", // the name typed last, kept only while this page is open
  show: () => set({ open: true }),
  hide: () => set({ open: false }),
  setBy: (by) => set({ by }),
}));

const count = (n: number) => n.toLocaleString("en-GB");
const plural = (n: number, one: string, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

/** Where the current setup stands: not checked, checked, approved, or changed since. */
export function ScopeState({ scope }: { scope: RunScope | null | undefined }) {
  const settled = useSaved()?.state === "saved";
  if (!scope) return <Chip>Not checked</Chip>;
  if (scope.state === "checking") return <Chip status="running">Checking</Chip>;
  if (scope.state !== "ready") return <Chip status="failed">Check failed</Chip>;
  if (scope.stale.length) return <Chip status="interrupted">Changed since the check</Chip>;
  if (!settled) return <Chip>Saving changes</Chip>;
  return <Chip status={scope.approval ? "completed" : "queued"}>{scope.approval ? "Approved" : "Checked"} · {short(scope.digest)}</Chip>;
}

/** The time to expect, stated with the run it is judged from, or that there is none. */
export function timeText(scope: RunScope): string {
  const t = scope.timing;
  if (!t) return "No completed run of this kind to judge the time from.";
  const span = t.low === t.high ? `About ${fmtSeconds(t.low)}` : `Between ${fmtSeconds(t.low)} and ${fmtSeconds(t.high)}`;
  return `${span}, judged from “${t.label}”: ${fmtSeconds(t.seconds)} for ${count(t.policy_months)} policy-months.`;
}

/** The run's currency, or each one with what it belongs to; empty when none is stated. */
export function currencyText(body: ScopeBody): string {
  if (body.currency) return body.currency;
  const parts = Object.entries(body.currencies).map(([code, currency]) => [currency, titleCase(code)]);
  for (const [name, own] of Object.entries(body.case_inputs))
    for (const [code, currency] of Object.entries(own.currencies))
      if (currency !== body.currencies[code]) parts.push([currency, `${titleCase(code)} in ${name}`]);
  return parts.some(([currency]) => currency) ? parts.map(([currency, what]) => `${currency ?? "Not stated"} (${what})`).join(", ") : "";
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="type-caption text-text-2">{label}</dt>
      <dd className="font-medium break-words">{children}</dd>
    </div>
  );
}

export function ScopeFacts({ body, digest }: { body: ScopeBody; digest: string }) {
  const currency = currencyText(body);
  const own = Object.entries(body.case_inputs);
  const named = (names: string[]) => (names.length > 6 ? `${names.slice(0, 6).join(", ")} and ${names.length - 6} more` : names.join(", "));
  return (
    <div className="flex flex-col gap-4">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
        <Fact label="Run type">{runTypeLabel(body.run_type)}</Fact>
        <Fact label="Valuation date">{body.valuation_date}</Fact>
        <Fact label="Projection term">{plural(body.projection_term, "year")}</Fact>
        <Fact label="Currency">{currency || <span className="text-warn">Not stated</span>}</Fact>
        <Fact label="Cases">{named(body.cases)}</Fact>
        <Fact label="Stresses">{body.stresses.length ? named(body.stresses) : "None"}</Fact>
        <Fact label="Outputs">{body.outputs.per_policy_month ? "With policy-month cashflows" : body.outputs.aggregate_only ? "Totals only" : "Totals and policies"}</Fact>
        <Fact label="Engine build">{body.build.build_id}</Fact>
        <Fact label="Scope">
          <span className="inline-flex items-center gap-1 font-mono text-[13px]" title={digest}>
            <Fingerprint size={13} aria-hidden="true" /> {short(digest)}
          </span>
        </Fact>
      </dl>
      <table className="grid-table w-full">
        <thead>
          <tr>
            <th>Product</th>
            <th className="num">Policies</th>
            <th className="num">Economic paths</th>
            <th>Bases</th>
          </tr>
        </thead>
        <tbody>
          {body.products.map((code) => (
            <tr key={code}>
              <td className="font-medium">{titleCase(code)}</td>
              <td className="num">{count(body.policies[code] ?? 0)}</td>
              <td className="num">{count(body.paths[code]?.count ?? 0)}</td>
              <td>{(body.bases[code] ?? []).join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {own.length > 0 && (
        <div>
          <h3 className="type-subhead mb-1">Cases with their own inputs</h3>
          <ul className="type-small list-disc pl-5">
            {own.map(([name, change]) => (
              <li key={name}>
                <span className="font-medium">{name}</span>{" "}
                <span className="text-text-2">
                  {Object.entries(change.policies).map(([code, n]) => `${plural(n, "policy", "policies")} of ${titleCase(code)}`).join(", ")}. Replaces {Object.keys(change.inputs).join(", ")}.
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Check, read and approve the run being set up, then start exactly that run. */
export function RunReview() {
  const { open, hide } = useReview();
  return (
    <Dialog open={open} onOpenChange={(next) => !next && hide()} wide title="Review the run" description="Every setting and input is checked without projecting. What you approve here is exactly what runs.">
      {open && <Review />}
    </Dialog>
  );
}

function Review() {
  const { workspace, runFile, setOpenRun } = useStudio();
  const { by, setBy, hide } = useReview();
  const draft = useDraft();
  const online = useConnection((s) => s.state === "online");
  const client = useQueryClient();
  const current = useRunScope(workspace, runFile);
  const scope = current.data?.scope ?? null;
  const keep = (next: RunScope) => client.setQueryData(scopeKey(workspace, runFile), { scope: next });
  const setup = () => toSetup(workspace!, runFile!, draft);

  const check = useMutation({
    mutationFn: async () => {
      await saveAll(); // the studio compares later checks with the stored edits
      return freezeScope(setup());
    },
    onSuccess: keep,
  });
  const approve = useMutation({
    mutationFn: (start: boolean) =>
      approveScope(scope!.id, scope!.digest!, by, setup()).then(async (approved) => {
        keep(approved);
        if (!start) return null;
        return (await runScope(approved.id, approved.digest!, setup())).run;
      }),
    onSuccess: (run) => {
      hide();
      if (!run) return;
      setOpenRun(run.id);
      void client.invalidateQueries({ queryKey: ["runs"] });
      navigate("results");
    },
    onError: () => void current.refetch(),
  });

  // Opening the review checks the run, unless a check of exactly this setup is at hand.
  const asked = useRef(false);
  const { mutate } = check;
  useEffect(() => {
    if (asked.current || !current.isFetchedAfterMount) return;
    asked.current = true;
    if (!usable(scope) && scope?.state !== "checking") mutate();
  }, [current.isFetchedAfterMount, scope, mutate]);

  // A refused approval says why the check is stale, which is shown below anyway.
  const problem = check.error ?? (scope?.stale.length ? null : approve.error) ?? current.error;
  const waiting = check.isPending || !current.data || (scope?.state === "checking" && !check.error);
  const checkAgain = () => {
    approve.reset(); // a refusal of the earlier check says nothing about this one
    check.mutate();
  };
  const again = (
    <Button icon={<RefreshCw size={14} />} busy={check.isPending} disabled={!online} onClick={checkAgain}>
      Check again
    </Button>
  );
  if (waiting && !problem) return <Spinner label={scope?.stage ? `Checking: ${scope.stage}` : "Checking every setting and input"} />;
  return (
    <div className="flex flex-col gap-4">
      {problem && <Notice tone="error"><div role="alert">{problem.message}</div></Notice>}
      {scope?.state === "failed" && (
        <Notice tone="error">
          <div role="alert" className="font-mono text-[12px] whitespace-pre-wrap">{scope.error}</div>
        </Notice>
      )}
      {scope?.state === "interrupted" && <Notice tone="warn">The studio stopped during this check.</Notice>}
      {!!scope?.stale.length && (
        <Notice tone="warn">
          <div role="alert">{scope.stale.join(" ")}</div>
        </Notice>
      )}
      {scope?.scope && scope.digest && (
        <>
          <ScopeFacts body={scope.scope} digest={scope.digest} />
          {!currencyText(scope.scope) && <Notice tone="warn">The currency is not stated, so this run cannot be checked against another run’s currency. Set it in Run setup.</Notice>}
          <section>
            <h3 className="type-subhead mb-1">Changes to {scope.run_file}</h3>
            {scope.changes.length ? (
              <ul className="type-small list-disc pl-5">
                {scope.changes.map((c, i) => (
                  <li key={i}>
                    <span className="font-medium">{c.name}</span> <span className="text-text-2">{c.detail}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="type-small text-text-2">None. The run file runs as it is.</p>
            )}
          </section>
          <section>
            <h3 className="type-subhead mb-1">Checks</h3>
            <ul className="type-small list-disc pl-5 text-text-2">
              {[...scope.summaries, ...scope.notes].map((line) => <li key={line}>{line}</li>)}
            </ul>
          </section>
          {scope.work && (
            <section>
              <h3 className="type-subhead mb-1">Size and time</h3>
              <p className="type-small text-text-2">
                Up to {count(scope.work.policy_months)} policy-months: {plural(scope.work.policies, "policy", "policies")}, {plural(scope.work.months, "month")}, {plural(scope.work.projections, "projection")}.
                {scope.work.detail_rows > 0 && ` The cashflow files hold up to ${fmtNumber(scope.work.detail_rows)} rows.`} {timeText(scope)}
              </p>
            </section>
          )}
        </>
      )}
      {scope?.approval && <Notice tone="ok">Approved{scope.approval.by ? ` by ${scope.approval.by}` : ""} on {fmtTime(scope.approval.at)}.</Notice>}
      <div className="flex flex-wrap items-end gap-2 border-t border-border pt-4">
        {usable(scope) ? (
          <>
            <Field label="Approved by" hint="Optional here. A governed job needs a name." className="min-w-56 flex-1">
              <Input value={by} maxLength={120} autoComplete="name" onChange={(e) => setBy(e.target.value)} />
            </Field>
            <div className="flex flex-wrap gap-2 pb-5">
              {again}
              <Button icon={<ShieldCheck size={15} />} disabled={!online} busy={approve.isPending && approve.variables === false} onClick={() => approve.mutate(false)}>
                Approve only
              </Button>
              <Button variant="primary" icon={<Play size={15} />} disabled={!online} busy={approve.isPending && approve.variables === true} onClick={() => approve.mutate(true)}>
                Approve and run
              </Button>
            </div>
          </>
        ) : (
          again
        )}
      </div>
    </div>
  );
}
