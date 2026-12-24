import { useEffect, useRef, useState } from "react";
import { useApi } from "@/api/provider";
import { browserSession, touchSession, usePreferences } from "@/state";
import { idleMs, type Draft, type DraftSlot } from "./session";

const empty: Draft = { text: "" };

/** The composer is keyed by thread and workspace. */
export function useDraft(thread: string | undefined) {
  const { workspace, identity } = useApi();
  const space = workspace ?? "";
  const user = identity.user;
  const slot = thread ?? "";
  const revision = usePreferences((state) => state.revision);
  const [storageSlot] = useState<DraftSlot>(() =>
    !browserSession.draft(space, user, slot) && browserSession.draft(space, user, slot, "recovery")
      ? "recovery" : "draft");
  const [draft, setDraft] = useState(() => browserSession.draft(space, user, slot, storageSlot) ?? empty);
  const [expires, setExpires] = useState(() => {
    const stored = browserSession.draftRecord(space, user, slot, storageSlot);
    return stored ? stored.edited + idleMs : 0;
  });
  const [sendingUntil, setSendingUntil] = useState(() =>
    browserSession.draftRecord(space, user, slot, storageSlot)?.sendingUntil ?? 0);
  const latest = useRef(draft);
  const inStorage = useRef(expires > 0);
  useEffect(() => browserSession.openComposer(space, user, slot, storageSlot), [space, user, slot, storageSlot]);
  useEffect(() => {
    // Another composer of this thread may have sent the draft shown here.
    function follow() {
      const stored = browserSession.draftRecord(space, user, slot, storageSlot);
      setSendingUntil(stored?.sendingUntil ?? 0);
      if (stored || !inStorage.current) return;
      inStorage.current = false;
      latest.current = empty;
      setDraft(empty);
      setExpires(0);
    }
    follow();
    const stop = browserSession.watchDrafts(follow);
    const timer = sendingUntil ? setTimeout(follow, Math.max(0, sendingUntil - Date.now())) : undefined;
    return () => { stop(); clearTimeout(timer); };
  }, [sendingUntil, space, user, slot, storageSlot]);
  useEffect(() => {
    if (!expires) return;
    const timer = setTimeout(() => {
      const stored = browserSession.draftRecord(space, user, slot, storageSlot);
      latest.current = stored?.value ?? empty;
      setDraft(latest.current);
      setExpires(stored ? stored.edited + idleMs : 0);
    }, Math.max(0, expires - Date.now()));
    return () => clearTimeout(timer);
  }, [expires, space, user, slot, storageSlot]);

  function edit(value: Draft) {
    latest.current = value;
    setDraft(value);
    browserSession.saveDraft(space, user, slot, value, storageSlot);
    inStorage.current = !!browserSession.draftRecord(space, user, slot, storageSlot);
    setSendingUntil(0);
    touchSession();
    setExpires(Date.now() + idleMs);
  }

  function beginSubmit() {
    const value = latest.current;
    const storedWorkspace = browserSession.workspace();
    const submitted = browserSession.draftRecord(space, user, slot, storageSlot);
    const unchanged = () => {
      const current = browserSession.draftRecord(space, user, slot, storageSlot);
      return !!current && current.value.text === value.text &&
        current.revision === submitted?.revision && current.edited === submitted?.edited;
    };
    if (submitted) browserSession.markDraft(space, user, slot, storageSlot, true);
    return {
      accepted() {
        if (usePreferences.getState().revision !== revision ||
            browserSession.workspace() !== storedWorkspace || latest.current !== value) return false;
        if (submitted || browserSession.draftRecord(space, user, slot, storageSlot)) {
          if (!unchanged()) return false;
          inStorage.current = false;
          browserSession.removeDraft(space, user, slot, storageSlot);
        }
        latest.current = empty;
        setDraft(empty);
        setExpires(0);
        return true;
      },
      refused() {
        if (unchanged()) browserSession.markDraft(space, user, slot, storageSlot, false);
      },
    };
  }

  return { draft, edit, beginSubmit, sending: sendingUntil > 0 };
}
