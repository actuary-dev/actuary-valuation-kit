import * as RadixDialog from "@radix-ui/react-dialog";
import type { ReactNode } from "react";
import { create } from "zustand";
import { Button, useFocusBack } from "./ui";

interface Question {
  title: string;
  body: ReactNode;
  /** The verb of what happens on yes, as the button says it. */
  action: string;
  danger?: boolean;
}

const useQuestion = create<{ asked: (Question & { answer: (yes: boolean) => void }) | null }>()(() => ({ asked: null }));

/** Ask before something that cannot be taken back. A second question answers the first with no. */
export const confirmed = (question: Question) =>
  new Promise<boolean>((resolve) => {
    useQuestion.getState().asked?.answer(false);
    const answer = (yes: boolean) => {
      useQuestion.setState({ asked: null });
      resolve(yes);
    };
    useQuestion.setState({ asked: { ...question, answer } });
  });

/** Shows the question that waits for an answer; one per page. */
export function ConfirmHost() {
  const asked = useQuestion((state) => state.asked);
  const focus = useFocusBack();
  if (!asked) return null;
  return (
    <RadixDialog.Root open onOpenChange={(open) => !open && asked.answer(false)}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="veil fixed inset-0 z-[60]" />
        <RadixDialog.Content {...focus} role="alertdialog" className="rise fixed inset-x-4 top-[22vh] z-[60] mx-auto max-w-md rounded-2xl border border-border bg-surface p-5 shadow-[var(--shadow-3)]">
          <RadixDialog.Title className="type-title">{asked.title}</RadixDialog.Title>
          <RadixDialog.Description asChild>
            <div className="mt-1.5 text-text-2">{asked.body}</div>
          </RadixDialog.Description>
          <div className="mt-5 flex justify-end gap-2">
            <Button onClick={() => asked.answer(false)}>Cancel</Button>
            <Button variant={asked.danger ? "destroy" : "primary"} onClick={() => asked.answer(true)}>
              {asked.action}
            </Button>
          </div>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}
