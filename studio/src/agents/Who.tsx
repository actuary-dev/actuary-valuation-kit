import { useQueryClient } from "@tanstack/react-query";
import { UserRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { agents } from "@/agents/api";
import { useApi } from "@/agents/provider";
import type { Role } from "@/agents/types";
import { Button, ErrorMessage } from "@/agents/ui";
import { Dialog, Field, Input } from "@/components/ui";

export const ROLES: Record<Role, [name: string, may: string]> = {
  viewer: ["Viewer", "Reads questions, answers and their evidence"],
  requester: ["Requester", "Also asks questions and decides about their own"],
  reviewer: ["Reviewer", "Also decides for others and signs off their answers"],
  admin: ["Administrator", "Also tries other settings for the agents"],
};

/** Who is asking, and the way to change it. The record of each answer and decision keeps the name. */
export function Who() {
  const { identity, canSend } = useApi();
  const [open, setOpen] = useState(false);
  return <>
    <Button icon={<UserRound size={15} aria-hidden="true" />} disabled={!canSend} aria-haspopup="dialog" title="Change who you act as" onClick={() => setOpen(true)}>
      {identity.user} · {ROLES[identity.role][0]}
    </Button>
    {open && <Become onClose={() => setOpen(false)} />}
  </>;
}

function Become({ onClose }: { onClose: () => void }) {
  const { identity } = useApi();
  const client = useQueryClient();
  const [user, setUser] = useState(identity.user);
  const [role, setRole] = useState(identity.role);
  const [saving, setSaving] = useState<{ busy: boolean; error?: unknown }>({ busy: false });
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!user.trim() || saving.busy) return;
    setSaving({ busy: true });
    try {
      client.setQueryData(["agents-identity"], await agents.become({ user: user.trim(), role }));
      client.removeQueries({ queryKey: ["agents"], type: "inactive" });
      onClose();
    } catch (error) {
      setSaving({ busy: false, error });
    }
  }
  return <Dialog open onOpenChange={(next) => !next && onClose()} title="Who are you?"
    description="The agents record this name with every question, decision and review. It is not a sign-in: AVK does not check who you are.">
    <form className="flex flex-col gap-4" onSubmit={(event) => void save(event)}>
      <Field label="Name"><Input value={user} maxLength={64} autoFocus onChange={(event) => setUser(event.target.value)} /></Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="type-caption mb-1 text-text-2">Role</legend>
        {(Object.keys(ROLES) as Role[]).map((key) => <label key={key} className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-border p-2.5 has-checked:border-accent has-checked:bg-accent-soft">
          <input type="radio" name="role" className="mt-0.5" checked={role === key} onChange={() => setRole(key)} />
          <span><span className="font-medium">{ROLES[key][0]}</span><span className="type-small block text-text-2">{ROLES[key][1]}</span></span>
        </label>)}
      </fieldset>
      <ErrorMessage error={saving.error} />
      <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={saving.busy} disabled={!user.trim()}>Save</Button></div>
    </form>
  </Dialog>;
}
