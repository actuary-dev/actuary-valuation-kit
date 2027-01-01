import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { useApi } from "@/agents/provider";
import type { AskRequest } from "@/agents/types";
import { go } from "@/agents/places";

type Submission = { accepted: () => boolean; refused: () => void };
/** The composer's draft; `sending` is true while any page is sending it. */
type Composer = { beginSubmit: () => Submission; sending: boolean };

const place = () => window.location.pathname + window.location.search;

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
      if (draft.accepted() && place() === origin) {
        onAccepted?.();
        go(page, summary.thread_id);
      }
      for (const key of ["threads", "thread", "answers"]) {
        void cache.invalidateQueries({ predicate: (query) => query.queryKey[1] === key });
      }
    },
    onSettled() { busy.current = false; },
  });
  function send(request: AskRequest) {
    if (busy.current || composer.sending) return;
    busy.current = true;
    ask.mutate({ request, draft: composer.beginSubmit(), origin: place() });
  }
  return { send, pending: ask.isPending || composer.sending, error: ask.error };
}
