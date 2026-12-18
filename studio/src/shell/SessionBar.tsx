import { useQueryClient } from "@tanstack/react-query";
import { CloudOff, KeyRound, LogOut, TabletSmartphone } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Notice } from "@/components/ui";
import { useConnection } from "@/store/connection";
import { endSession, followDrafts, settle, useSession } from "@/store/drafts";
import { draftKey, useSaved, useStudio } from "@/store/studio";

const clock = (stamp: number) => new Date(stamp).toLocaleTimeString("en-GB");

/** Follows the drafts while the app is open and refreshes every screen after a reconnect. */
export function useDraftSync() {
  const client = useQueryClient();
  useEffect(() => followDrafts(() => void client.invalidateQueries()), [client]);
}

/** Says when work on screen is not stored or not current, and what happens to it. */
export function SessionBar() {
  const { state, verified } = useConnection();
  const { ended, dismiss } = useSession();
  const saved = useSaved();
  const { workspace, runFile } = useStudio();
  const [error, setError] = useState<string | null>(null);
  const key = draftKey(workspace, runFile);
  const choose = (keep: "mine" | "theirs") => {
    setError(null);
    settle(key, keep).catch((e: Error) => setError(e.message));
  };
  return (
    <div className="flex shrink-0 flex-col gap-2 px-4 lg:px-6 [&>*]:mt-3">
      {state === "offline" && (
        <Notice tone="warn">
          <div role="alert" className="flex items-start gap-2">
            <CloudOff size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span>
              <strong>The studio is not answering. Reconnecting…</strong> {verified ? `Last verified at ${clock(verified)}; figures on screen are from then.` : "It has not answered yet."} Your changes stay on this page and are saved when it answers again. Keep this tab open.
            </span>
          </div>
        </Notice>
      )}
      {ended && (
        <Notice tone="warn">
          <div role="alert" className="flex flex-wrap items-center gap-2">
            <LogOut size={16} className="shrink-0" aria-hidden="true" />
            <span className="flex-1">{ended}</span>
            <Button size="sm" onClick={dismiss}>
              Continue
            </Button>
          </div>
        </Notice>
      )}
      {saved?.state === "conflict" && (
        <Notice tone="warn">
          <div role="alert" className="flex flex-wrap items-center gap-2">
            <TabletSmartphone size={16} className="shrink-0" aria-hidden="true" />
            <span className="flex-1">The changes to {runFile} were also edited in another tab. Nothing more is saved here until you choose one.{error && ` ${error}`}</span>
            <Button size="sm" onClick={() => choose("theirs")}>
              Load the other tab’s
            </Button>
            <Button size="sm" onClick={() => choose("mine")}>
              Keep these
            </Button>
          </div>
        </Notice>
      )}
    </div>
  );
}

const SAVED_LABEL = { loading: "Loading changes…", saved: "Changes saved", unsaved: "Not saved yet", saving: "Saving…", conflict: "Not saved" };

/** One quiet word on whether the studio holds the changes on screen. */
export function SaveState() {
  const saved = useSaved();
  const offline = useConnection((s) => s.state === "offline");
  if (!saved) return null;
  const waiting = offline && saved.state !== "saved";
  return (
    <span role="status" className="type-caption font-normal text-text-2">
      {waiting ? "Will be saved on reconnect" : SAVED_LABEL[saved.state]}
    </span>
  );
}

export function EndSession() {
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="mt-2 -ml-2 text-rail-text hover:bg-rail-2 hover:text-white"
        icon={<LogOut size={13} />}
        title="Remove every unsaved change now, as when leaving a shared computer"
        onClick={() => {
          setError(null);
          if (confirm("End this session? Every change you have not run is removed. Finished runs stay.")) endSession().catch((e: Error) => setError(e.message));
        }}
      >
        End session
      </Button>
      {error && <div role="alert">{error}</div>}
    </>
  );
}

/** Shown when this browser has not opened the link the studio printed. */
export function Locked() {
  return (
    <main className="paper grid h-full place-items-center p-6">
      <div className="max-w-lg rounded-2xl border border-border bg-surface p-8 shadow-[var(--shadow-2)]">
        <KeyRound size={28} className="text-accent" aria-hidden="true" />
        <h1 className="type-display mt-3">Open the studio from its link</h1>
        <p className="mt-2 text-text-2">Other accounts on this computer can reach this address, so the studio answers only a browser that opened the link it printed when it started.</p>
        <ol className="mt-4 list-decimal space-y-1 pl-5">
          <li>Go to the window where you started avk-studio.</li>
          <li>Open the link it shows. It ends with #key= and a long code.</li>
        </ol>
        <p className="type-small mt-4 text-text-2">If that window is closed, start avk-studio again. Your runs and unsaved changes are kept.</p>
      </div>
    </main>
  );
}
