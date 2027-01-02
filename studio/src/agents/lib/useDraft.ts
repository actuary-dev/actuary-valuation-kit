import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import type { PairChoice } from "@/agents/lib/selection";
import { useApi } from "@/agents/provider";

/** A question being written, with the two valuations it is about. Kept in this tab until it is sent. */
export interface Draft { text: string; choice?: PairChoice | null }

interface Questions {
  drafts: Record<string, Draft | undefined>;
  sending: Record<string, boolean>;
  write: (key: string, draft?: Draft) => void;
  mark: (key: string, sending: boolean) => void;
}
export const useQuestions = create<Questions>()(persist((set) => ({
  drafts: {},
  sending: {},
  write: (key, draft) => set((s) => ({ drafts: { ...s.drafts, [key]: draft } })),
  mark: (key, sending) => set((s) => ({ sending: { ...s.sending, [key]: sending } })),
}), { name: "avk-studio-questions", storage: createJSONStorage(() => sessionStorage), partialize: ({ drafts }) => ({ drafts }) }));

const empty: Draft = { text: "" };

/** The draft of one thread, or of a new one. Two places that show the same thread share it. */
export function useDraft(thread = "") {
  const key = `${useApi().identity.user} ${thread}`;
  const draft = useQuestions((s) => s.drafts[key]) ?? empty;
  const sending = useQuestions((s) => !!s.sending[key]);
  const { write, mark } = useQuestions.getState();
  return {
    draft,
    sending,
    edit: (value: Draft) => write(key, value),
    beginSubmit() {
      const sent = useQuestions.getState().drafts[key];
      mark(key, true);
      return {
        /** Whether the draft is still the one that was sent. If so it is done with. */
        accepted() {
          mark(key, false);
          if (useQuestions.getState().drafts[key] !== sent) return false;
          write(key);
          return true;
        },
        refused: () => mark(key, false),
      };
    },
  };
}
