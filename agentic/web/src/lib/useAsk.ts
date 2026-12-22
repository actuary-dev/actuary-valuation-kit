import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { useApi } from "@/api/provider";
import type { AskRequest } from "@/api/types";
import { go } from "@/route";

type Submission = { accepted: () => boolean; refused: () => void };

/** Sends one question at a time and opens its thread, unless the reader has moved on. */
export function useAsk(page: "ask" | "explore", beginSubmit: () => Submission, onAccepted?: () => void) {
  const { api } = useApi();
  const cache = useQueryClient();
  const sending = useRef(false);
  const ask = useMutation({
    mutationFn: ({ request }: { request: AskRequest; draft: Submission }) => api.ask(request),
    onError: (_error, { draft }) => draft.refused(),
    onSuccess() {
      for (const key of ["threads", "thread", "answers"]) {
        void cache.invalidateQueries({ predicate: (query) => query.queryKey[3] === key });
      }
    },
    onSettled() { sending.current = false; },
  });
  function send(request: AskRequest) {
    if (sending.current) return;
    sending.current = true;
    const origin = window.location.hash;
    const draft = beginSubmit();
    ask.mutate({ request, draft }, { onSuccess: (summary) => {
      if (draft.accepted() && window.location.hash === origin) {
        onAccepted?.();
        go(page, summary.thread_id);
      }
    } });
  }
  return { send, pending: ask.isPending, error: ask.error };
}
