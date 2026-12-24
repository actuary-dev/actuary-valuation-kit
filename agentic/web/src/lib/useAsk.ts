import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { useApi } from "@/api/provider";
import type { AskRequest } from "@/api/types";
import { go } from "@/route";

type Submission = { accepted: () => boolean; refused: () => void };
/** The composer's draft; `sending` is true while any page is sending it. */
type Composer = { beginSubmit: () => Submission; sending: boolean };

/** Sends one question at a time and opens its thread, unless the reader has moved on. */
export function useAsk(page: "ask" | "explore", composer: Composer, onAccepted?: () => void) {
  const { api } = useApi();
  const cache = useQueryClient();
  const busy = useRef(false);
  const ask = useMutation({
    mutationFn: ({ request }: { request: AskRequest; draft: Submission; origin: string }) => api.ask(request),
    onError: (_error, { draft }) => draft.refused(),
    // Here and not in send: React Query drops a call's own callbacks once the composer has unmounted.
    onSuccess(summary, { draft, origin }) {
      if (draft.accepted() && window.location.hash === origin) {
        onAccepted?.();
        go(page, summary.thread_id);
      }
      for (const key of ["threads", "thread", "answers"]) {
        void cache.invalidateQueries({ predicate: (query) => query.queryKey[3] === key });
      }
    },
    onSettled() { busy.current = false; },
  });
  function send(request: AskRequest) {
    if (busy.current || composer.sending) return;
    busy.current = true;
    ask.mutate({ request, draft: composer.beginSubmit(), origin: window.location.hash });
  }
  return { send, pending: ask.isPending || composer.sending, error: ask.error };
}
